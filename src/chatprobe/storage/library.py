"""Biblioteca local e snapshots imutáveis de prompts."""

import json
from dataclasses import asdict, dataclass, replace
from uuid import uuid4

from src.chatprobe.browser.smoke import PRODUCT_OPTIONS, parse_scenario
from src.chatprobe.browser.timing import utc_now


@dataclass(frozen=True)
class Prompt:
    title: str
    content: str
    mode: str = "ai"
    description: str = ""
    expected: str = ""
    tags: str = ""
    product: str = ""
    favorite: bool = False

    def validate(self):
        if not self.title.strip() or not self.content.strip() or self.mode not in {"ai", "json"}:
            raise ValueError("Informe título, conteúdo e modo válidos.")
        if self.mode == "json":
            parse_scenario(json.loads(self.content))


class Library:
    def __init__(self, store):
        self.store = store

    def collections(self, *, with_product=False):
        columns = ",c.product" if with_product else ""
        with self.store.transaction() as db:
            return db.execute(f"""SELECT c.id,c.name,c.description,COUNT(p.id){columns} FROM library_collections c
                LEFT JOIN prompts p ON p.collection_id=c.id GROUP BY c.id ORDER BY c.name COLLATE NOCASE""").fetchall()

    def collection_name(self, identifier):
        if not identifier:
            return ""
        with self.store.transaction() as db:
            row = db.execute("SELECT name FROM library_collections WHERE id=?", (identifier,)).fetchone()
        return row[0] if row else ""

    @staticmethod
    def destination(db, identifier):
        if identifier is None:
            return ""
        row = db.execute("SELECT product FROM library_collections WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ValueError("A coleção selecionada não está mais disponível.")
        return row[0]

    def migrate_products(self):
        # Keep the original collection ID whenever its product is unambiguous.
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            groups = db.execute("SELECT id,name,description,created_at,updated_at FROM library_collections WHERE product=''").fetchall()
            for identifier, name, description, created, updated in groups:
                rows = db.execute("SELECT id,json_extract(metadata,'$.product') FROM prompts WHERE collection_id=?",
                                  (identifier,)).fetchall()
                recognized = {product for _, product in rows if product in PRODUCT_OPTIONS}
                if len(recognized) == 1 and all(product in recognized for _, product in rows):
                    db.execute("UPDATE library_collections SET product=? WHERE id=?", (recognized.pop(), identifier))
                    continue
                for product in sorted(recognized):
                    target = uuid4().hex
                    db.execute("INSERT INTO library_collections VALUES (?,?,?,?,?,?,?)",
                               (target, name, description, created, updated, product, identifier))
                    db.executemany("UPDATE prompts SET collection_id=? WHERE id=?",
                                   ((target, key) for key, value in rows if value == product))

    def collection(self, name, description="", identifier=None, *, product=None):
        if not name.strip():
            raise ValueError("Informe um nome para a coleção.")
        if product is not None and product not in PRODUCT_OPTIONS:
            raise ValueError("Selecione um produto para a coleção.")
        stamp = utc_now()
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            if identifier:
                old_product = self.destination(db, identifier)
                if product and old_product and old_product != product and db.execute(
                    "SELECT 1 FROM prompts WHERE collection_id=? LIMIT 1", (identifier,)
                ).fetchone():
                    raise ValueError("Mova os prompts antes de alterar o produto da coleção.")
                db.execute("UPDATE library_collections SET name=?,description=?,updated_at=?,product=? WHERE id=?",
                           (name.strip(), description, stamp, product or old_product, identifier))
                if product and not old_product:
                    for prompt_id, title, mode, content, data in db.execute(
                        "SELECT id,title,mode,content,metadata FROM prompts WHERE collection_id=?", (identifier,)
                    ).fetchall():
                        prompt = Prompt(**json.loads(data)) if data else Prompt(title, content, mode)
                        self.save_prompt(db, replace(prompt, product=product), identifier, prompt_id)
            else:
                identifier = uuid4().hex
                db.execute("INSERT INTO library_collections VALUES (?,?,?,?,?,?,NULL)",
                           (identifier, name.strip(), description, stamp, stamp, product or ""))
        return identifier

    def save(self, prompt, collection=None, identifier=None):
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            return self.save_prompt(db, prompt, collection, identifier)

    def save_prompt(self, db, prompt, collection, identifier=None):
        prompt.validate()
        product = self.destination(db, collection)
        if product and product != prompt.product:
            raise ValueError("O produto do prompt precisa corresponder ao produto da coleção.")
        snapshot = json.dumps(asdict(prompt), ensure_ascii=False)
        stamp = utc_now()
        if identifier is None:
            identifier = db.execute("""INSERT INTO prompts(title,mode,content,created_at,updated_at,collection_id,metadata)
                VALUES(?,?,?,?,?,?,?)""", (prompt.title, prompt.mode, prompt.content, stamp, stamp, collection, snapshot)).lastrowid
        else:
            changed = db.execute("""UPDATE prompts SET title=?,mode=?,content=?,updated_at=?,collection_id=?,metadata=?
                WHERE id=?""", (prompt.title, prompt.mode, prompt.content, stamp, collection, snapshot, identifier))
            if not changed.rowcount:
                raise ValueError("Prompt indisponível.")
        previous = db.execute("SELECT version,snapshot FROM prompt_revisions WHERE prompt_id=? ORDER BY version DESC LIMIT 1",
                              (identifier,)).fetchone()
        if previous is None or previous[1] != snapshot:
            db.execute("INSERT INTO prompt_revisions VALUES (?,?,?,?)",
                       (identifier, 1 if previous is None else previous[0]+1, snapshot, stamp))
        return identifier

    def import_prompts(self, prompts, collection, *, allow_duplicates=False, update=False):
        added = skipped = 0
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            product = self.destination(db, collection)
            existing = {content_key(content): identifier for identifier, content in db.execute(
                "SELECT id,content FROM prompts WHERE collection_id IS ?", (collection,))}
            for prompt in prompts:
                signature = content_key(prompt.content)
                duplicate_id = existing.get(signature)
                if duplicate_id and not (allow_duplicates or update):
                    skipped += 1
                    continue
                if product:
                    prompt = replace(prompt, product=product)
                identifier = self.save_prompt(db, prompt, collection, duplicate_id if update else None)
                existing[signature] = identifier
                added += 1
        return added, skipped

    def prompts(self, collection=None, query="", favorite=False, mode="", *,
                product="", tag="", created="", updated="", order="title"):
        sorts = {
            "title": "p.title COLLATE NOCASE",
            "created": "p.created_at DESC",
            "updated": "p.updated_at DESC",
            "last_run": "(SELECT MAX(started_at) FROM tests WHERE library_prompt_id=CAST(p.id AS TEXT)) DESC",
            "runs": "(SELECT COUNT(*) FROM tests WHERE library_prompt_id=CAST(p.id AS TEXT)) DESC",
        }
        if order not in sorts:
            raise ValueError("Ordenação inválida.")
        with self.store.transaction() as db:
            db.create_function("fold", 1, lambda x: (x or "").casefold())
            rows = db.execute(f"""SELECT p.id,p.collection_id,p.title,p.mode,p.content,p.metadata,
                  COALESCE((SELECT MAX(version) FROM prompt_revisions WHERE prompt_id=p.id),1)
                  FROM prompts p LEFT JOIN library_collections c ON c.id=p.collection_id
                  WHERE (? IS NULL OR p.collection_id=?) AND (?='' OR p.mode=?)
                  AND (?=0 OR json_extract(p.metadata,'$.favorite')=1)
                  AND (?='' OR instr(fold(p.title || ' ' || p.content || ' ' || COALESCE(p.metadata,'') || ' ' || COALESCE(c.name,'')),?)>0)
                  AND (?='' OR json_extract(p.metadata,'$.product')=?)
                  AND (?='' OR instr(fold(json_extract(p.metadata,'$.tags')),?)>0)
                  AND p.created_at>=? AND p.updated_at>=?
                  ORDER BY {sorts[order]},p.id""",
                              (collection, collection, mode, mode, favorite, query, query.casefold(),
                               product, product, tag, tag.casefold(), created, updated)).fetchall()
        return [(identifier, group, Prompt(**json.loads(data)) if data else Prompt(title, content, mode), revision)
                for identifier, group, title, mode, content, data, revision in rows]

    def versions(self, identifier):
        with self.store.transaction() as db:
            return [(version, Prompt(**json.loads(snapshot)), stamp) for version, snapshot, stamp in db.execute(
                "SELECT version,snapshot,created_at FROM prompt_revisions WHERE prompt_id=? ORDER BY version DESC",
                (identifier,))]

    def delete(self, identifiers):
        with self.store.transaction() as db:
            db.executemany("DELETE FROM prompts WHERE id=?", ((identifier,) for identifier in identifiers))

    def move(self, identifiers, destination):
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            product = self.destination(db, destination)
            for identifier in identifiers:
                row = db.execute("SELECT title,content,mode,metadata FROM prompts WHERE id=?", (identifier,)).fetchone()
                if row is None:
                    raise ValueError("Prompt indisponível.")
                title, content, mode, data = row
                prompt = Prompt(**json.loads(data)) if data else Prompt(title, content, mode)
                self.save_prompt(db, replace(prompt, product=product) if product else prompt, destination, identifier)

    def duplicate_collection(self, identifier):
        rows = self.prompts(identifier)
        source = next((row for row in self.collections(with_product=True) if row[0] == identifier), None)
        if source is None:
            raise ValueError("Coleção indisponível.")
        target = self.collection(f"{source[1]} (cópia)", source[2], product=source[4] or None)
        for _, _, prompt, _ in rows:
            self.save(prompt, target)
        return target

    def delete_collection(self, identifier):
        with self.store.transaction() as db:
            db.execute("DELETE FROM library_collections WHERE id=?", (identifier,))


def content_key(content):
    return content.strip().replace("\r\n", "\n")


def parse_simplified(document):
    records = []
    for position, item in enumerate(document, 1):
        try:
            if not isinstance(item, dict):
                raise ValueError("Esperado um objeto.")
            title, prompt, tags = item.get("title", item.get("titulo")), item.get("prompt"), item.get("tags")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("Informe title ou titulo como texto não vazio.")
            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError("Informe prompt como texto não vazio.")
            if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                raise ValueError("Informe tags como uma lista de textos, que pode estar vazia.")
        except ValueError as error:
            records.append((position, None, str(error)))
        else:
            records.append((position, Prompt(title.strip(), prompt, tags=", ".join(tags)), ""))
    return records


def import_records(content, suffix):
    document = json.loads(content) if suffix == ".json" else None
    if isinstance(document, list):
        return parse_simplified(document), True
    records = []
    for position, prompt in enumerate(parse_import(content, suffix), 1):
        try:
            prompt.validate()
        except (ValueError, TypeError, AttributeError) as error:
            records.append((position, None, str(error)))
        else:
            records.append((position, prompt, ""))
    return records, False


def parse_import(content, suffix):
    if suffix == ".md" and content.startswith("<!-- chatprobe:v1 -->"):
        _, _, payload = content.partition("\n```json\n")
        if payload:
            body, _, _ = payload.partition("\n```")
            return parse_import(body, ".json")
    if suffix == ".json":
        document = json.loads(content)
        if isinstance(document, list):
            return [prompt for _, prompt, _ in parse_simplified(document) if prompt is not None]
        if isinstance(document, dict) and "initial_message" in document:
            return [Prompt("Roteiro JSON", content, "json")]
        if not isinstance(document, dict) or document.get("version") != 1 or not isinstance(document.get("prompts"), list):
            raise ValueError("Formato de biblioteca JSON inválido.")
        return [Prompt(**item) for item in document["prompts"]]
    import re
    parts = re.split(r"(?m)^--- CHATPROBE ---\r?\n", content)
    return [Prompt(next((line.strip().lstrip("# ") for line in part.splitlines() if line.strip()), "Prompt")[:100],
                   part) for part in parts if part.strip()]


def export_library(rows, suffix):
    exported = {"version": 1, "prompts": [asdict(row[2]) for row in rows]}
    if suffix == ".txt":
        return "\n--- CHATPROBE ---\n".join(row[2].content for row in rows)
    encoded = json.dumps(exported, ensure_ascii=False, indent=2)
    if suffix == ".md":
        return "<!-- chatprobe:v1 -->\n# Biblioteca de prompts\n\n```json\n" + encoded + "\n```\n"
    return encoded + "\n"

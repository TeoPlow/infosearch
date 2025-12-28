import asyncio
import motor.motor_asyncio
import os
import yaml
from bs4 import BeautifulSoup

def extract_visible_text_from_html(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.extract()

    main = soup.select_one("#mw-content-text")
    if main is not None:
        return main.get_text(" ", strip=True)

    return soup.get_text(" ", strip=True)


CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.yaml")
OUTPUT_FILE = "dataset.txt"

def load_config(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

async def main():
    cfg = load_config(CONFIG_PATH)
    db_cfg = cfg.get("db", {})
    mongo_uri = db_cfg.get("uri", "mongodb://root:example@localhost:27017/")
    mongo_db = db_cfg.get("database", "parser_db")
    collection_name = cfg.get("boolean_index", {}).get("source_collection", "pages")

    client = motor.motor_asyncio.AsyncIOMotorClient(mongo_uri)
    db = client[mongo_db]
    collection = db[collection_name]

    print(f"Exporting from {mongo_db}.{collection_name} to {OUTPUT_FILE}...")

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        count = 0
        async for doc in collection.find():
            url = doc.get("url", "")
            text = doc.get("text", "")
            if not text:
                html = doc.get("raw_html", "")
                if html:
                    text = extract_visible_text_from_html(html)

            if not text:
                continue

            clean_text = " ".join(text.split())
            f.write(f"{url}\t{clean_text}\n")
            count += 1

            if count % 100 == 0:
                print(f"Processed {count} docs")

    print(f"Done. Exported {count} documents.")

if __name__ == "__main__":
    asyncio.run(main())

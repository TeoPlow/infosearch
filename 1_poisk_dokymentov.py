import asyncio
import aiohttp
import motor.motor_asyncio
from bs4 import BeautifulSoup
from datetime import datetime

WIKI_API = "https://ru.wikipedia.org/w/api.php"
WIKI_BASE = "https://ru.wikipedia.org/wiki/"


mongo_client = motor.motor_asyncio.AsyncIOMotorClient(
    "mongodb://root:example@localhost:27017/"
)
db = mongo_client["parser_db"]
collection = db["pages"]


async def fetch_html(session, url):
    """Асинхронная загрузка HTML-страницы статьи."""
    try:
        async with session.get(url) as resp:
            if resp.status != 200:
                print(f"HTTP {resp.status} при fetch {url}")
                return ""
            return await resp.text()
    except Exception as e:
        print(f"Ошибка при fetch {url}: {e}")
        return ""


def extract_text(html):
    """Получение title и очищенного текста."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.extract()

    title = soup.title.string.strip() if soup.title else None
    text = soup.get_text(" ", strip=True)
    return title, text


async def process_page(session, url, semaphore):
    """Скачивает и сохраняет статью по её URL."""
    async with semaphore:
        print(f"Статья → {url}")
        html = await fetch_html(session, url)
        if not html:
            print("  Ошибка загрузки")
            return

        title, clean_text = extract_text(html)

        doc = {
            "url": url,
            "title": title,
            "text": clean_text,
            "raw_html": html,
            "raw_size": len(html.encode()),
            "text_size": len(clean_text.encode()),
            "fetched_at": datetime.now(),
        }

        await collection.insert_one(doc)
        print("Сохранено!")


async def fetch_category_members(session, cmtitle, cmtype, cmcontinue=None, limit=500):
    """Запрос к MediaWiki API для получения членов категории.

    cmtype: "page" | "subcat" | "file" (или комбинация через |).
    Возвращает (members, next_continue).
    """

    params = {
        "action": "query",
        "format": "json",
        "list": "categorymembers",
        "cmtitle": cmtitle,
        "cmtype": cmtype,
        "cmlimit": limit,
    }
    if cmcontinue:
        params["cmcontinue"] = cmcontinue

    try:
        async with session.get(WIKI_API, params=params) as resp:
            if resp.status != 200:
                print(f"HTTP {resp.status} при запросе categorymembers {cmtitle}")
                return [], None
            data = await resp.json()
    except Exception as e:
        print(f"Ошибка при запросе categorymembers {cmtitle}: {e}")
        return [], None

    members = data.get("query", {}).get("categorymembers", [])
    cont = data.get("continue", {}).get("cmcontinue")
    return members, cont


async def get_category_pages(session, root_category, seen_categories, article_titles, max_pages=None):
    """Рекурсивно обходит категорию через MediaWiki API.

    root_category: строка вида "Категория:Населённые_пункты_России".
    article_titles: множество заголовков статей (str), которые мы собираем.
    max_pages: необязательный лимит на общее число статей.
    """

    queue = [root_category]
    print(f"\nСобираю статьи из категории (API): {root_category}")

    while queue:
        cat_title = queue.pop()
        if cat_title in seen_categories:
            continue
        seen_categories.add(cat_title)

        print(f"  Категория: {cat_title}")

        cmcontinue = None
        while True:
            subcats, cmcontinue = await fetch_category_members(
                session,
                cmtitle=cat_title,
                cmtype="subcat",
                cmcontinue=cmcontinue,
            )
            for m in subcats:
                subcat_title = m.get("title")
                if subcat_title and subcat_title not in seen_categories:
                    queue.append(subcat_title)

            if not cmcontinue:
                break

        cmcontinue = None
        while True:
            pages, cmcontinue = await fetch_category_members(
                session,
                cmtitle=cat_title,
                cmtype="page",
                cmcontinue=cmcontinue,
            )

            for m in pages:
                title = m.get("title")
                if not title:
                    continue

                if ":" in title:
                    continue

                article_titles.add(title)

                if max_pages and len(article_titles) >= max_pages:
                    break

            print(f"    Статей собрано (уникальных): {len(article_titles)}")

            if (max_pages and len(article_titles) >= max_pages) or not cmcontinue:
                break

        if max_pages and len(article_titles) >= max_pages:
            break

    print(f"  Итого статей из корневой категории {root_category}: {len(article_titles)}")


async def print_statistics():
    total = await collection.count_documents({})
    if total == 0:
        print("Нет документов.")
        return

    raw_total = 0
    text_total = 0

    async for d in collection.find():
        raw_total += d.get("raw_size", 0)
        text_total += d.get("text_size", 0)

    print("\n===== СТАТИСТИКА =====")
    print(f"Документов: {total}")
    print(f"Raw HTML: {raw_total/1024:.2f} KB")
    print(f"Текст: {text_total/1024:.2f} KB")
    print(f"Средний raw: {raw_total/total:.2f} B")
    print(f"Средний txt: {text_total/total:.2f} B")
    print("=======================\n")


async def main():
    categories = [
        "Категория:Населённые_пункты_России",
        "Категория:Населённые_пункты_Украины",
    ]

    max_pages = 50000

    headers = {
        "User-Agent": "MyStudyBot/1.0 (https://study.com; studdy@study.com)",
        "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
    }

    async with aiohttp.ClientSession(headers=headers) as session:
        seen_categories = set()
        article_titles = set()

        for cat in categories:
            await get_category_pages(
                session,
                root_category=cat,
                seen_categories=seen_categories,
                article_titles=article_titles,
                max_pages=max_pages,
            )

        print(f"\nОбщее количество собранных заголовков: {len(article_titles)}\n")

        urls = [WIKI_BASE + title.replace(" ", "_") for title in article_titles]
        semaphore = asyncio.Semaphore(10)
        tasks = [process_page(session, url, semaphore) for url in urls]
        await asyncio.gather(*tasks)

    await print_statistics()


if __name__ == "__main__":
    asyncio.run(main())

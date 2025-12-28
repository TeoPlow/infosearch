import asyncio
import hashlib
import os
import signal
import socket
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import unquote, urljoin, urlparse, urlunparse

import aiohttp
import yaml
import motor.motor_asyncio
from bs4 import BeautifulSoup
from pymongo import ReturnDocument


def _utc_now() -> datetime:
	return datetime.now(timezone.utc)


def _unix_ts(dt: Optional[datetime] = None) -> int:
	if dt is None:
		dt = _utc_now()
	return int(dt.timestamp())


def normalize_url(raw_url: str, base_url: Optional[str] = None) -> Optional[str]:
	if not raw_url:
		return None

	raw_url = raw_url.strip()
	if raw_url.startswith("#"):
		return None
	if raw_url.startswith("mailto:") or raw_url.startswith("javascript:"):
		return None

	if base_url:
		raw_url = urljoin(base_url, raw_url)

	parsed = urlparse(raw_url)
	if parsed.scheme not in ("http", "https"):
		return None

	scheme = parsed.scheme.lower()
	netloc = parsed.netloc

	userinfo = ""
	hostport = netloc
	if "@" in netloc:
		userinfo, hostport = netloc.rsplit("@", 1)
		userinfo = userinfo + "@"

	host = hostport
	port = ""
	if ":" in hostport and not hostport.endswith("]"):
		host, port = hostport.rsplit(":", 1)

	host = host.lower()
	if (scheme == "http" and port == "80") or (scheme == "https" and port == "443"):
		port = ""

	netloc_norm = userinfo + host + ((":" + port) if port else "")

	path = parsed.path or "/"
	while "//" in path:
		path = path.replace("//", "/")

	normalized = urlunparse(
		(
			scheme,
			netloc_norm,
			path,
			parsed.params,
			parsed.query,
			"",
		)
	)
	return normalized


def sha256_text(text: str) -> str:
	return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()


def extract_links(html: str, base_url: str) -> Set[str]:
	soup = BeautifulSoup(html, "html.parser")
	links: Set[str] = set()
	for a in soup.find_all("a"):
		href = a.get("href")
		norm = normalize_url(href, base_url=base_url)
		if norm:
			links.add(norm)
	return links


def domain_allowed(url: str, allowed_domains: Optional[Iterable[str]]) -> bool:
	if not allowed_domains:
		return True
	host = urlparse(url).hostname or ""
	host = host.lower()
	for d in allowed_domains:
		d = (d or "").lower()
		if not d:
			continue
		if host == d or host.endswith("." + d):
			return True
	return False


def wiki_url_allowed(url: str, allowed_namespaces: Iterable[str], allow_query: bool) -> bool:
	"""Фильтр ссылок для Википедии.

	- Разрешаем только /wiki/... (без /w/index.php)
	- По умолчанию запрещаем query-параметры (action=..., oldid=...)
	- Разрешаем только главные статьи (без двоеточия) и Категория:
	"""
	parsed = urlparse(url)
	if not parsed.path.startswith("/wiki/"):
		return False
	if parsed.query and not allow_query:
		return False

	title = unquote(parsed.path[len("/wiki/") :])
	if not title:
		return False

	if ":" not in title:
		namespace = ""
	else:
		namespace = title.split(":", 1)[0]

	allowed = set(allowed_namespaces)
	return namespace in allowed


@dataclass
class RobotConfig:
	# БД
	mongo_uri: str
	mongo_db: str
	pages_collection: str
	frontier_collection: str

	# Основная логика
	source_name: str
	start_urls: List[str]
	allowed_domains: List[str]
	delay_seconds: float
	concurrency: int
	max_pages: Optional[int]
	revisit_after_seconds: int
	request_timeout_seconds: int
	lock_timeout_seconds: int
	user_agent: str
	accept_language: str

	# Фильтрация URL
	url_filter_mode: str
	allowed_wiki_namespaces: List[str]
	allow_query_params: bool


def load_config(path: str) -> RobotConfig:
	with open(path, "r", encoding="utf-8") as f:
		data = yaml.safe_load(f) or {}

	db = data.get("db", {})
	logic = data.get("logic", {})
	url_filter = logic.get("url_filter", {}) or {}

	return RobotConfig(
		mongo_uri=db.get("uri", "mongodb://root:example@localhost:27017/"),
		mongo_db=db.get("database", "crawler_db"),
		pages_collection=db.get("pages_collection", "pages"),
		frontier_collection=db.get("frontier_collection", "frontier"),
		source_name=logic.get("source_name", "unknown_source"),
		start_urls=list(logic.get("start_urls", []) or []),
		allowed_domains=list(logic.get("allowed_domains", []) or []),
		delay_seconds=float(logic.get("delay_seconds", 1.0)),
		concurrency=int(logic.get("concurrency", 5)),
		max_pages=logic.get("max_pages"),
		revisit_after_seconds=int(logic.get("revisit_after_seconds", 7 * 24 * 3600)),
		request_timeout_seconds=int(logic.get("request_timeout_seconds", 30)),
		lock_timeout_seconds=int(logic.get("lock_timeout_seconds", 10 * 60)),
		user_agent=str(
			logic.get("user_agent", "MyStudyBot/2.0 (+https://example.com; contact@example.com)")
		),
		accept_language=str(logic.get("accept_language", "ru-RU,ru;q=0.9,en;q=0.8")),
		url_filter_mode=str(url_filter.get("mode", "wikipedia")),
		allowed_wiki_namespaces=list(url_filter.get("allowed_wiki_namespaces", ["", "Категория"]) or []),
		allow_query_params=bool(url_filter.get("allow_query_params", False)),
	)


class GlobalRateLimiter:
	def __init__(self, delay_seconds: float):
		self._delay = max(0.0, float(delay_seconds))
		self._lock = asyncio.Lock()
		self._next_allowed = 0.0

	async def wait(self) -> None:
		if self._delay <= 0:
			return
		async with self._lock:
			now = time.monotonic()
			if now < self._next_allowed:
				await asyncio.sleep(self._next_allowed - now)
			self._next_allowed = time.monotonic() + self._delay


class SearchRobot:
	def __init__(self, cfg: RobotConfig):
		self.cfg = cfg
		self.stop_event = asyncio.Event()
		self.rate_limiter = GlobalRateLimiter(cfg.delay_seconds)
		self.worker_id = f"{socket.gethostname()}:{os.getpid()}"

		client = motor.motor_asyncio.AsyncIOMotorClient(cfg.mongo_uri)
		db = client[cfg.mongo_db]
		self.pages = db[cfg.pages_collection]
		self.frontier = db[cfg.frontier_collection]

		self._processed_new_or_changed = 0

	async def ensure_indexes(self) -> None:
		await self.pages.create_index("url", unique=True)
		await self.frontier.create_index("url", unique=True)
		await self.frontier.create_index([("status", 1), ("next_fetch_at", 1)])
		await self.frontier.create_index([("status", 1), ("locked_at", 1)])

	async def seed_frontier(self) -> None:
		for u in self.cfg.start_urls:
			norm = normalize_url(u)
			if not norm:
				continue
			await self.frontier.update_one(
				{"url": norm},
				{
					"$setOnInsert": {
						"url": norm,
						"status": "pending",
						"discovered_at": _unix_ts(),
						"next_fetch_at": 0,
						"tries": 0,
					}
				},
				upsert=True,
			)

	async def _claim_next_url(self) -> Optional[str]:
		now_ts = _unix_ts()
		stale_lock_before = now_ts - self.cfg.lock_timeout_seconds

		query = {
			"$or": [
				{"status": "pending"},
				{"status": "done", "next_fetch_at": {"$lte": now_ts}},
				{"status": "in_progress", "locked_at": {"$lte": stale_lock_before}},
			]
		}
		update = {
			"$set": {
				"status": "in_progress",
				"locked_at": now_ts,
				"locked_by": self.worker_id,
			},
			"$inc": {"tries": 1},
		}

		doc = await self.frontier.find_one_and_update(
			query,
			update,
			sort=[("next_fetch_at", 1), ("discovered_at", 1)],
			return_document=ReturnDocument.AFTER,
		)
		if not doc:
			return None
		return doc.get("url")

	async def _enqueue_links(self, urls: Iterable[str]) -> None:
		now_ts = _unix_ts()
		for u in urls:
			if not domain_allowed(u, self.cfg.allowed_domains):
				continue

			if self.cfg.url_filter_mode == "wikipedia" and "wikipedia.org" in u:
				if not wiki_url_allowed(
					u,
					allowed_namespaces=self.cfg.allowed_wiki_namespaces,
					allow_query=self.cfg.allow_query_params,
				):
					continue
			
			await self.frontier.update_one(
				{"url": u},
				{
					"$setOnInsert": {
						"url": u,
						"status": "pending",
						"discovered_at": now_ts,
						"next_fetch_at": 0,
						"tries": 0,
					}
				},
				upsert=True,
			)

	async def _fetch(self, session: aiohttp.ClientSession, url: str) -> Tuple[int, Dict[str, str], str]:
		headers: Dict[str, str] = {}
		existing = await self.pages.find_one({"url": url}, projection={"etag": 1, "last_modified": 1})
		if existing:
			if existing.get("etag"):
				headers["If-None-Match"] = existing["etag"]
			if existing.get("last_modified"):
				headers["If-Modified-Since"] = existing["last_modified"]

		await self.rate_limiter.wait()
		timeout = aiohttp.ClientTimeout(total=self.cfg.request_timeout_seconds)
		async with session.get(url, headers=headers, timeout=timeout) as resp:
			text = ""
			if resp.status != 304:
				text = await resp.text(errors="ignore")
			return resp.status, dict(resp.headers), text

	async def _mark_done(self, url: str, next_fetch_at: int) -> None:
		await self.frontier.update_one(
			{"url": url},
			{"$set": {"status": "done", "next_fetch_at": next_fetch_at, "locked_at": None, "locked_by": None}},
		)

	async def _mark_failed(self, url: str, error: str) -> None:
		await self.frontier.update_one(
			{"url": url},
			{
				"$set": {
					"status": "pending",
					"last_error": error[:500],
					"locked_at": None,
					"locked_by": None,
				}
			},
		)

	async def process_one(self, session: aiohttp.ClientSession, url: str) -> None:
		try:
			status, headers, html = await self._fetch(session, url)
			now_ts = _unix_ts()
			next_fetch_at = now_ts + self.cfg.revisit_after_seconds

			if status == 304:
				await self.pages.update_one(
					{"url": url},
					{"$set": {"checked_at": now_ts, "source_name": self.cfg.source_name}},
					upsert=True,
				)
				await self._mark_done(url, next_fetch_at)
				return

			if status != 200:
				await self.pages.update_one(
					{"url": url},
					{
						"$set": {
							"url": url,
							"source_name": self.cfg.source_name,
							"checked_at": now_ts,
							"http_status": status,
						}
					},
					upsert=True,
				)
				await self._mark_done(url, next_fetch_at)
				return

			content_hash = sha256_text(html)
			existing = await self.pages.find_one(
				{"url": url}, projection={"content_sha256": 1, "etag": 1, "last_modified": 1}
			)
			old_hash = (existing or {}).get("content_sha256")

			if old_hash == content_hash:
				await self.pages.update_one(
					{"url": url},
					{
						"$set": {
							"checked_at": now_ts,
							"source_name": self.cfg.source_name,
							"http_status": 200,
						}
					},
					upsert=True,
				)
				await self._mark_done(url, next_fetch_at)
			else:
				doc = {
					"url": url,
					"raw_html": html,
					"source_name": self.cfg.source_name,
					"fetched_at": now_ts,
					"checked_at": now_ts,
					"http_status": 200,
					"etag": headers.get("ETag"),
					"last_modified": headers.get("Last-Modified"),
					"content_sha256": content_hash,
					"raw_size": len(html.encode("utf-8", errors="ignore")),
				}
				await self.pages.update_one({"url": url}, {"$set": doc}, upsert=True)
				self._processed_new_or_changed += 1
				await self._mark_done(url, next_fetch_at)

				links = extract_links(html, base_url=url)
				await self._enqueue_links(links)

		except asyncio.CancelledError:
			raise
		except Exception as e:
			await self._mark_failed(url, str(e))

	async def worker(self, worker_num: int) -> None:
		headers = {
			"User-Agent": self.cfg.user_agent,
			"Accept-Language": self.cfg.accept_language,
		}
		async with aiohttp.ClientSession(headers=headers) as session:
			while not self.stop_event.is_set():
				if self.cfg.max_pages is not None and self._processed_new_or_changed >= int(self.cfg.max_pages):
					self.stop_event.set()
					break

				url = await self._claim_next_url()
				if not url:
					await asyncio.sleep(0.5)
					continue

				print(f"[W{worker_num}] → {url}")
				await self.process_one(session, url)

	async def run(self) -> None:
		await self.ensure_indexes()
		await self.seed_frontier()

		tasks = [asyncio.create_task(self.worker(i + 1)) for i in range(max(1, self.cfg.concurrency))]

		try:
			await asyncio.gather(*tasks)
		finally:
			for t in tasks:
				if not t.done():
					t.cancel()
			await asyncio.gather(*tasks, return_exceptions=True)


def _install_signal_handlers(robot: SearchRobot) -> None:
	def _handler(signum: int, _frame: Any = None) -> None:
		print(f"\nПолучен сигнал {signum}, останавливаю робота...")
		robot.stop_event.set()

	try:
		signal.signal(signal.SIGINT, _handler)
		signal.signal(signal.SIGTERM, _handler)
	except Exception:
		pass


def _usage() -> str:
	return (
		"Использование:\n"
		"python 2_poiskovoy_robot.py        # возьмёт config.yaml рядом со скриптом\n"
		"python 2_poiskovoy_robot.py path/to/config.yaml"
	)


def _default_config_path() -> str:
	return os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.yaml")


async def main(argv: List[str]) -> int:
	if len(argv) == 1:
		config_path = _default_config_path()
	elif len(argv) == 2:
		config_path = argv[1]
	else:
		print(_usage())
		return 2

	if not os.path.exists(config_path):
		print(f"Конфиг не найден: {config_path}")
		print(_usage())
		return 2

	cfg = load_config(config_path)
	if not cfg.start_urls:
		print("В конфиге не задано logic.start_urls — нечего обходить.")
		return 2

	robot = SearchRobot(cfg)
	_install_signal_handlers(robot)

	print("===== Поисковый робот =====")
	print(f"DB: {cfg.mongo_uri} / {cfg.mongo_db}")
	print(f"Источник: {cfg.source_name}")
	print(f"Delay: {cfg.delay_seconds}s, Concurrency: {cfg.concurrency}")
	print(f"Revisit: {cfg.revisit_after_seconds}s")
	print("===========================")

	await robot.run()
	print("Остановлено.")
	return 0


if __name__ == "__main__":
	raise SystemExit(asyncio.run(main(sys.argv)))

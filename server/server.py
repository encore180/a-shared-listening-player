import asyncio
import uuid
from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from urllib.parse import quote, urljoin
from bs4 import BeautifulSoup
import requests
import os
import time

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CLIENT_DIR = os.path.join(BASE_DIR, "../client")
STATIC_DIR = os.path.join(CLIENT_DIR, "static")
INDEX_FILE = os.path.join(CLIENT_DIR, "index.html")

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

BASE_URL = "https://eu.hitmo-top.com"
HEADERS = {"User-Agent": "Mozilla/5.0"}

# ---------- Парсинг (без изменений) ----------
def parse_page(url, visited=set()):
    response = requests.get(url, headers=HEADERS)
    soup = BeautifulSoup(response.text, "html.parser")
    tracks = []
    for track_div in soup.select("div.track__info"):
        title_el = track_div.select_one(".track__title")
        title = title_el.get_text(strip=True) if title_el else "Неизвестно"
        artist_el = track_div.select_one(".track__desc")
        artist = artist_el.get_text(strip=True) if artist_el else "Неизвестно"
        link_el = track_div.select_one("a.track__download-btn[href$='.mp3']")
        if link_el and link_el.get("href"):
            mp3_url = urljoin(BASE_URL, link_el["href"])
            tracks.append({
                "url": mp3_url,
                "title": title,
                "artist": artist,
                "name": f"{artist} - {title}"
            })
    pages = []
    for a in soup.select("section.pagination a.pagination__link"):
        href = a.get('href')
        if href:
            full_url = urljoin(BASE_URL, href)
            if full_url not in visited:
                pages.append(full_url)
    return tracks, pages

def search_artist_all_pages(artist_name):
    query = quote(artist_name)
    start_url = f"{BASE_URL}/search?q={query}"
    all_tracks = []
    to_visit = [start_url]
    visited = set()
    while to_visit:
        url = to_visit.pop(0)
        visited.add(url)
        tracks, pages = parse_page(url, visited)
        all_tracks.extend(tracks)
        for page in pages:
            if page not in visited and page not in to_visit:
                to_visit.append(page)
    return all_tracks

# ---------- Общая очередь (SharedQueue) ----------
class SharedQueue:
    def __init__(self):
        self.tracks = []
        self.current_index = -1
        self.lock = asyncio.Lock()

        # Состояние синхронизации
        self.is_playing = False
        self.started_at = 0      # timestamp начала воспроизведения
        self.paused_at = 0       # позиция паузы

    def _generate_id(self):
        return str(uuid.uuid4())

    async def add_track(self, track_data):
        async with self.lock:
            track = track_data.copy()
            track['id'] = self._generate_id()
            self.tracks.append(track)

            if self.current_index == -1:
                self.current_index = 0

            return self.get_state()

    async def remove_track(self, track_id):
        async with self.lock:
            index = None
            for i, t in enumerate(self.tracks):
                if t['id'] == track_id:
                    index = i
                    break

            if index is None:
                return None

            del self.tracks[index]

            if self.current_index > index:
                self.current_index -= 1
            elif self.current_index == index:
                self.is_playing = False
                self.paused_at = 0
                if len(self.tracks) == 0:
                    self.current_index = -1
                else:
                    self.current_index = min(self.current_index, len(self.tracks) - 1)

            return self.get_state()

    async def next_track(self):
        async with self.lock:
            if not self.tracks:
                return None

            if self.current_index < len(self.tracks) - 1:
                self.current_index += 1

            self.is_playing = False
            self.paused_at = 0

            return self.get_state()

    async def prev_track(self):
        async with self.lock:
            if not self.tracks:
                return None

            if self.current_index > 0:
                self.current_index -= 1

            self.is_playing = False
            self.paused_at = 0

            return self.get_state()

    async def play_track(self, track_id):
        async with self.lock:
            for i, t in enumerate(self.tracks):
                if t['id'] == track_id:
                    self.current_index = i
                    break

            self.is_playing = False
            self.paused_at = 0

            return self.get_state()

    async def play(self):
        async with self.lock:
            if self.current_index == -1:
                return None

            self.is_playing = True
            self.started_at = time.time() - self.paused_at
            return self.get_state()

    async def pause(self):
        async with self.lock:
            if self.current_index == -1:
                return None

            self.is_playing = False
            self.paused_at = time.time() - self.started_at
            return self.get_state()

    def get_state(self):
        return {
            "queue": self.tracks.copy(),
            "currentIndex": self.current_index,
            "isPlaying": self.is_playing,
            "startedAt": self.started_at,
            "pausedAt": self.paused_at
        }

shared_queue = SharedQueue()

# ---------- ConnectionManager (доработан) ----------
class ConnectionManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []
        self.usernames: dict[WebSocket, str] = {}

    async def connect(self, websocket: WebSocket, username: str):
        await websocket.accept()
        self.active_connections.append(websocket)
        self.usernames[websocket] = username
        await self.broadcast_users()

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        self.usernames.pop(websocket, None)

    async def broadcast_users(self):
        users = list(self.usernames.values())
        for connection in self.active_connections:
            await connection.send_json({"type": "users", "users": users})

    async def broadcast_state(self, state: dict):
        """Отправить состояние очереди всем подключённым клиентам"""
        message = {"type": "queue_update", **state}
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except:
                pass

manager = ConnectionManager()

# ---------- HTTP‑роуты (без изменений) ----------
@app.get("/")
def index():
    return FileResponse(INDEX_FILE)

@app.get("/search")
def search(artist: str):
    try:
        tracks = search_artist_all_pages(artist)
        return JSONResponse(content={"tracks": tracks})
    except Exception as e:
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.get("/stream")
def stream_track(url: str = Query(...)):
    r = requests.get(url, headers=HEADERS, stream=True)
    return StreamingResponse(r.iter_content(chunk_size=1024), media_type="audio/mpeg")

# ---------- WebSocket (обработка действий) ----------
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    # временное имя пользователя
    temp_name = f"User{len(manager.active_connections)+1}"
    await manager.connect(websocket, temp_name)

    # 1. Сразу отправляем текущее состояние очереди
    await websocket.send_json({
        "type": "queue_update",
        **shared_queue.get_state()
    })

    try:
        while True:
            data = await websocket.receive_json()
            action = data.get("action")

            new_state = None

            if action == "add_track":
                new_state = await shared_queue.add_track(data["track"])

            elif action == "remove_track":
                new_state = await shared_queue.remove_track(data["trackId"])

            elif action == "play_track":
                new_state = await shared_queue.play_track(data["trackId"])

            elif action == "next":
                new_state = await shared_queue.next_track()

            elif action == "prev":
                new_state = await shared_queue.prev_track()

            elif action == "play":
                new_state = await shared_queue.play()

            elif action == "pause":
                new_state = await shared_queue.pause()

            # ВАЖНО: проверяем не на truthy, а на None
            if new_state is not None:
                await manager.broadcast_state(new_state)

    except WebSocketDisconnect:
        manager.disconnect(websocket)
        await manager.broadcast_users()
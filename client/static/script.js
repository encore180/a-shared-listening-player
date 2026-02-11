// ---------- DOM элементы ----------
const searchInput = document.getElementById("searchInput");
const searchBtn = document.getElementById("searchBtn");
const tracksDiv = document.getElementById("tracks");
const loading = document.getElementById("loading");
const queueFrame = document.getElementById("queueFrame");
const currentTrackEl = document.getElementById("currentTrack");

const playBtn = document.getElementById("playPauseBtn");
const playIcon = document.getElementById("playPauseIcon");
const prevBtn = document.getElementById("prevBtn");
const nextBtn = document.getElementById("nextBtn");
const progressWrapper = document.getElementById("progressWrapper");
const progressFill = document.getElementById("progressFill");
const volumeSlider = document.getElementById("volumeSlider");

// ---------- Аудио ----------
const audio = new Audio();

// ---------- Состояние ----------
let queue = [];
let currentIndex = -1;

let isPlaying = false;
let startedAt = 0;
let pausedAt = 0;

// ---------- WebSocket ----------
const wsProtocol = location.protocol === "https:" ? "wss" : "ws";
const ws = new WebSocket(`${wsProtocol}://${location.host}/ws`);

ws.onopen = () => console.log("WebSocket connected");

ws.onmessage = (event) => {
    const data = JSON.parse(event.data);

    if (data.type === "users") {
        renderUsers(data.users);
    }

    else if (data.type === "queue_update") {
        const prevIndex = currentIndex;

        queue = data.queue;
        currentIndex = data.currentIndex;
        isPlaying = data.isPlaying;
        startedAt = data.startedAt;
        pausedAt = data.pausedAt;

        renderQueue();
        updateCurrentTrack();
        updateAudioSrc(prevIndex);
        syncPlayback();
    }
};

ws.onclose = () => console.log("WebSocket disconnected");

// ---------- Отправка действий ----------
function sendAction(action, payload = {}) {
    console.log("Sending action:", action);
    ws.send(JSON.stringify({ action, ...payload }));
}

function addTrack(track) {
    sendAction("add_track", { track });
}

function removeTrack(trackId) {
    sendAction("remove_track", { trackId });
}

function playTrack(trackId) {
    sendAction("play_track", { trackId });
}

function nextTrack() {
    sendAction("next");
}

function prevTrack() {
    sendAction("prev");
}

// ---------- Синхронизация ----------
function syncPlayback() {
    if (currentIndex < 0 || !queue[currentIndex]) return;

    if (isPlaying) {
        const now = Date.now() / 1000;
        const position = now - startedAt;

        if (Math.abs(audio.currentTime - position) > 0.5) {
            audio.currentTime = position;
        }

        audio.play().catch(e => console.log("Play prevented:", e));
        playIcon.src = "/static/images/pause.svg";
    } else {
        audio.pause();
        audio.currentTime = pausedAt;
        playIcon.src = "/static/images/play.svg";
    }
}

// ---------- Обновление src ----------
function updateAudioSrc(prevIndex) {
    if (currentIndex === prevIndex) return;

    if (currentIndex >= 0 && queue[currentIndex]) {
        const track = queue[currentIndex];
        audio.src = `/stream?url=${encodeURIComponent(track.url)}`;
        audio.load();
    } else {
        audio.src = "";
    }
}

// ---------- Отрисовка очереди ----------
function renderQueue() {
    queueFrame.innerHTML = "";

    queue.forEach((track, idx) => {
        const div = document.createElement("div");
        div.className = "queue__track";
        if (idx === currentIndex) div.classList.add("current");

        const nameSpan = document.createElement("span");
        nameSpan.textContent = `${idx + 1}. ${track.name}`;
        nameSpan.onclick = () => playTrack(track.id);

        const removeBtn = document.createElement("span");
        removeBtn.className = "remove__btn";
        removeBtn.textContent = "✖";
        removeBtn.onclick = (e) => {
            e.stopPropagation();
            removeTrack(track.id);
        };

        div.appendChild(nameSpan);
        div.appendChild(removeBtn);
        queueFrame.appendChild(div);
    });

    queueFrame.scrollTop = queueFrame.scrollHeight;
}

// ---------- Текущий трек ----------
function updateCurrentTrack() {
    if (currentIndex >= 0 && queue[currentIndex]) {
        currentTrackEl.textContent = queue[currentIndex].name;
    } else {
        currentTrackEl.textContent = "Нет трека";
    }
}

// ---------- Пользователи ----------
function renderUsers(users) {
    let usersDiv = document.getElementById("usersList");

    if (!usersDiv) {
        usersDiv = document.createElement("div");
        usersDiv.id = "usersList";
        usersDiv.style.position = "absolute";
        usersDiv.style.top = "10px";
        usersDiv.style.left = "10px";
        usersDiv.style.color = "white";
        usersDiv.style.backgroundColor = "rgba(0,0,0,0.5)";
        usersDiv.style.padding = "5px";
        usersDiv.style.borderRadius = "5px";
        document.body.appendChild(usersDiv);
    }

    usersDiv.innerHTML = "<b>Online:</b><br>" + users.join("<br>");
}

// ---------- Поиск ----------
async function searchTracks() {
    const artist = searchInput.value.trim();
    if (!artist) return;

    tracksDiv.innerHTML = "";
    loading.style.display = "block";

    try {
        const res = await fetch(`/search?artist=${encodeURIComponent(artist)}`);
        const data = await res.json();

        loading.style.display = "none";

        if (data.error) {
            tracksDiv.textContent = "Ошибка: " + data.error;
            return;
        }

        if (data.tracks.length === 0) {
            tracksDiv.textContent = "Треки не найдены.";
            return;
        }

        data.tracks.forEach(track => {
            const div = document.createElement("div");
            div.className = "track";
            div.textContent = track.name;
            div.onclick = () => addTrack(track);
            tracksDiv.appendChild(div);
        });

    } catch (e) {
        loading.style.display = "none";
        tracksDiv.textContent = "Ошибка сети.";
    }
}

// ---------- UI события ----------
searchBtn.addEventListener("click", searchTracks);
searchInput.addEventListener("keypress", e => {
    if (e.key === "Enter") searchTracks();
});

// Play / Pause (через сервер!)
playBtn.addEventListener("click", () => {
    if (isPlaying) {
        sendAction("pause");
    } else {
        sendAction("play");
    }
});

nextBtn.addEventListener("click", nextTrack);
prevBtn.addEventListener("click", prevTrack);

audio.addEventListener("ended", nextTrack);

audio.addEventListener("timeupdate", () => {
    if (audio.duration) {
        const percent = (audio.currentTime / audio.duration) * 100;
        progressFill.style.width = percent + "%";
    }
});

progressWrapper.addEventListener("click", e => {
    if (!audio.duration) return;

    const rect = progressWrapper.getBoundingClientRect();
    const clickX = e.clientX - rect.left;
    const width = rect.width;
    const newTime = (clickX / width) * audio.duration;

    audio.currentTime = newTime;
});

audio.volume = volumeSlider.value / 100;
volumeSlider.addEventListener("input", () => {
    audio.volume = volumeSlider.value / 100;
});

// Иконка по умолчанию
playIcon.src = "/static/images/play.svg";

# 🎵 PIPI — TUI музыкальный плеер

[![Build](https://github.com/vovapro01345/pipi/actions/workflows/build.yml/badge.svg)](https://github.com/vovapro01345/pipi/actions/workflows/build.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)

PIPI — терминальный музыкальный плеер с 3D-обложками, визуализатором, статистикой прослушиваний, плейлистами и загрузкой из SoundCloud.

```
┌─ Playlists ─┐ ┌─ Tracks ────────────────────┐ ┌─ Now Playing ──┐
│ ★ Favorites │ │ ★ 1  Song          Artist    │ │    ▄▄▄▄▄▄      │
│ ▶ Queue     │ │ · 2  Another       Artist    │ │   ████████     │
│ 🕐 Recent   │ │ · 3  Third         Artist    │ │    ▀▀▀▀▀▀      │
└─────────────┘ └─────────────────────────────┘ │ ▁▂▅█▇▆▃▁▂▅█▇▆▃  │
                                                 └────────────────┘
```

## Возможности

- 🎨 3D-вращение обложек с настройкой скорости
- 📊 Визуализатор спектра (FFmpeg → FFT)
- ⭐ Избранное, свои плейлисты, умные подборки
- 📈 Статистика прослушиваний (топ, недавние)
- 🔊 Кроссфейд, нормализация, регулировка скорости
- 🎭 6 встроенных тем + свои из `.themes/*.json`
- 🌐 Загрузка из SoundCloud через Worker + MITM-прокси
- 🖼️ Свои обложки для любого трека
- 🌍 Русский / English

## Установка

### Готовый EXE (Windows)

1. Скачай `pipi.exe` из [Releases](https://github.com/vovapro01345/pipi/releases)
2. Положи рядом `yt-dlp.exe` (см. ниже) — нужен для загрузки
3. Запусти

### Из исходников

```bash
git clone https://github.com/vovapro01345/pipi.git
cd pipi
python -m pip install -r requirements.txt
python PIPI.py
```

### FFmpeg

Нужен для визуализатора и конвертации скорости:

- **Windows**: `winget install ffmpeg` или положи `ffmpeg.exe` рядом с `pipi.exe`
- **Linux**: `sudo apt install ffmpeg`
- **macOS**: `brew install ffmpeg`

Если `imageio-ffmpeg` установлен — PIPI найдёт его автоматически.

### yt-dlp (для скачивания)

- **Windows**: скачай [yt-dlp.exe](https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe) и положи рядом с `pipi.exe`
- **Linux/macOS**: `pip install -U yt-dlp` (PIPI будет вызывать его как модуль)

## Конфигурация

При первом запуске создаётся `config.json` рядом с приложением:

```json
{
  "root_dir": "C:\\Users\\YOU\\Music\\PIPI",
  "worker_host": "jolly-frog-733a.vovapro013456.workers.dev",
  "profile_url": "https://soundcloud.com/vova-37171671",
  "mitm_host": "127.0.0.1",
  "mitm_port": 8888,
  "seek_step": 5,
  "log_level": "INFO"
}
```

Указать альтернативный конфиг:

```bash
python PIPI.py --config path/to/config.json
pipi.exe --config path\to\config.json
```

## Горячие клавиши

| Клавиша | Действие |
|---|---|
| `Space` | Пауза / продолжить |
| `N` / `P` | Следующий / предыдущий |
| `,` / `.` | −5 с / +5 с |
| `+` / `-` | Громкость |
| `V` | Вкл/выкл 3D-вращение |
| `F` | В избранное |
| `Q` | В очередь |
| `C` | Своя обложка |
| `Ctrl+N` | Новый плейлист |
| `Ctrl+F` | Глобальный поиск |
| `S` | Настройки |
| `F11` | Полный экран |
| `D` | Скачать все плейлисты |
| `?` | Справка |
| `Ctrl+C` | Выход |

## Сборка EXE

```bash
# 1. Ставим зависимости
pip install -r requirements-dev.txt

# 2. Скачиваем yt-dlp.exe (обязательно для скачивания)
curl -L -o yt-dlp.exe https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe

# 3. Собираем
pyinstaller PIPI.spec --clean --noconfirm

# 4. Кладём yt-dlp.exe рядом
copy yt-dlp.exe dist\
```

Готовый `dist\pipi.exe` ~60 МБ.

Или одной командой: `build.bat`

## Как это работает

```
PIPI ──▶ pygame.mixer ──▶ аудиоустройство
  │
  ├─▶ ffmpeg ──▶ PCM ──▶ numpy.fft ──▶ визуализатор
  │
  ├─▶ mutagen ──▶ теги / обложки ──▶ PIL ──▶ ANSI-рендер
  │
  └─▶ MITM :8888 ──▶ Worker ──▶ SoundCloud
                       │
                       └─▶ yt-dlp.exe ──▶ mp3
```

Загрузка идёт через локальный MITM-прокси, который перенаправляет запросы на Cloudflare Worker. Это обходит региональные блокировки SoundCloud.

## Лицензия

MIT — см. [LICENSE](LICENSE)

## Благодарности

- [Textual](https://github.com/Textualize/textual) — TUI-фреймворк
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) — загрузка
- [FFmpeg](https://ffmpeg.org/) — обработка звука
# PIPI — музыкальный плеер для терминала

**PIPI 10.0.0** — консольный музыкальный плеер на Python с интерфейсом Textual. В этой версии проект разделён на модули, исправлены ошибки индексации и работы с SQLite, улучшена обработка загрузок и добавлена система Python-плагинов.

## Возможности

- Интерфейс TUI на Textual с управлением клавиатурой.
- Рекурсивное сканирование музыкальной папки и индексирование MP3, M4A, OPUS, OGG, FLAC, WAV, AAC, WMA, AIFF, APE и WEBM.
- Поиск по названию, исполнителю, альбому и пути к файлу.
- Сортировка по названию, исполнителю, дате и длительности.
- Избранное, очередь, пользовательские плейлисты, история и топ прослушиваний.
- Воспроизведение, пауза, перемотка, громкость (включая 0%), повтор и скорость от 0,5× до 2×.
- Обложки из тегов аудиофайлов и папок, пользовательские обложки и анимированный предпросмотр.
- Визуализатор на NumPy и FFmpeg. Анализ ограничен первыми пятью минутами трека.
- Шесть цветовых тем: Dracula, Nord, Gruvbox, Tokyo, Solarized и Monokai.
- Загрузка через `yt-dlp` с включённой проверкой TLS-сертификатов.
- Система плагинов с событиями, действиями и методами жизненного цикла.

## Требования

- Python 3.10 или новее.
- Windows, Linux или macOS.
- Устройство вывода звука для воспроизведения.
- FFmpeg рекомендуется для визуализатора, изменения скорости и конвертации форматов, которые Pygame не поддерживает напрямую. В качестве резервного источника FFmpeg используется пакет `imageio-ffmpeg`.

## Установка

```bash
git clone https://github.com/vovapro01345/pipi.git
cd pipi
python -m venv .venv
```

**Windows PowerShell:**

```powershell
.\.venv\Scripts\Activate.ps1
```

**Linux / macOS:**

```bash
source .venv/bin/activate
```

Установка зависимостей и запуск:

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python PIPI.py
```

При первом запуске создаются `config.json` и музыкальная папка `~/Music/PIPI`. При желании можно заранее скопировать `config.example.json` в `config.json` и изменить параметры.

## Настройка

Пример `config.json`:

```json
{
  "root_dir": "~/Music/PIPI",
  "profile_url": "https://soundcloud.com/your-profile",
  "seek_step": 5,
  "log_level": "INFO",
  "volume": 0.8,
  "speed": 1.0,
  "repeat": "off",
  "theme": "dracula",
  "visualizer": true,
  "spin_enabled": true,
  "spin_speed": 45,
  "cover_quality": 80,
  "normalize": true,
  "plugins": {
    "enabled": ["example_tools"]
  }
}
```

Параметры проверяются при загрузке: громкость ограничивается диапазоном `0.0–1.0`, скорость — `0.5–2.0`, качество обложек — `40–100`. Значение громкости `0` считается корректным и не заменяется на значение по умолчанию.

При первом запуске настройки импортируются из `config.json` в SQLite. После этого значения, которые пользователь меняет через интерфейс, сохраняются в базе и имеют приоритет над исходным JSON. Если JSON повреждён, приложение по возможности сохраняет его как `config.json.broken` и создаёт файл настроек заново.

## Горячие клавиши

| Клавиша | Действие |
|---|---|
| `Space` | Пауза / продолжить |
| `N` / `P` | Следующий / предыдущий трек |
| `,` / `.` | Перемотка назад / вперёд |
| `+` / `-` | Громкость больше / меньше |
| `F` | Добавить в избранное / убрать |
| `Q` | Добавить выбранный трек в очередь |
| `C` | Установить / удалить свою обложку |
| `Ctrl+Q` | Открыть очередь |
| `Ctrl+H` | Недавно прослушанные |
| `Ctrl+T` | Самые прослушиваемые |
| `Ctrl+N` | Создать плейлист |
| `Ctrl+A` | Добавить трек в плейлист |
| `Ctrl+D` | Удалить трек из текущего плейлиста |
| `/` | Фильтр текущего списка |
| `Ctrl+F` | Поиск по всей библиотеке |
| `Ctrl+S` | Сменить сортировку |
| `V` | Включить / выключить вращение обложки |
| `S` | Настройки: тема, обложки, скорость, повтор и другое |
| `Ctrl+P` | Открыть менеджер плагинов |
| `D` | Загрузить плейлисты профиля из `profile_url` через yt-dlp |
| `E` | Экспортировать текущий список в M3U8 |
| `R` | Повторно просканировать библиотеку |
| `F11` | Полноэкранный режим |
| `?` | Справка |
| `Ctrl+C` | Выход |

## Система плагинов

Плагины — обычные Python-файлы в папке `plugins/`. Плагин загружается только тогда, когда его имя добавлено в `plugins.enabled` в `config.json`. Имя файла без `.py` должно совпадать со значением `id` класса плагина.

Минимальный пример:

```python
from pipi.plugin_api import BasePlugin, PluginContext


class Plugin(BasePlugin):
    id = "hello_plugin"
    name = "Hello plugin"
    version = "1.0.0"
    description = "Пример расширения"

    def on_load(self, context: PluginContext) -> None:
        self.context = context
        context.register_action("hello", "Сказать привет", self.say_hello)
        context.subscribe("track_changed", self.on_track_changed)

    def say_hello(self) -> None:
        self.context.app.notify("Привет из плагина!")

    def on_track_changed(self, path=None, **kwargs) -> None:
        self.context.logger.info("Сейчас играет: %s", path)

    def on_unload(self) -> None:
        pass
```

Доступные элементы `PluginContext`:

- `context.app` — экземпляр главного Textual-приложения.
- `context.store` — обёртка SQLite.
- `context.player` — текущий аудиоплеер.
- `context.library` — сканер музыкальной библиотеки.
- `context.register_action(id, title, callback)` — добавляет действие в меню `Ctrl+P`.
- `context.subscribe(event, callback)` — подписывает функцию на событие.
- `context.logger` — логгер конкретного плагина.

Приложение отправляет события `track_selected` и `track_changed`. Обработчики получают именованные аргументы; у `track_changed` есть `path` и `track`.

Управление из командной строки:

```bash
python PIPI.py --list-plugins
python PIPI.py --enable-plugin hello_plugin
python PIPI.py --disable-plugin hello_plugin
python PIPI.py --no-plugins
```

**Важно:** плагины выполняются с теми же правами, что и PIPI. Они не изолированы в песочнице и могут обращаться к файлам, сети и API Python. Включайте только плагины, исходный код которых вы проверили и которым доверяете.

## Загрузки

Установите `yt-dlp` вместе с зависимостями из `requirements.txt`, укажите ссылку в `profile_url` в `config.json` и нажмите `D`.

Новая версия запускает `yt-dlp` напрямую и не использует старый самодельный MITM-прокси и параметр отключения проверки TLS-сертификатов. Это безопаснее и проще в поддержке, но загрузка с источника, который блокирует прямое подключение, может не работать. Соблюдайте правила площадки и авторские права на загружаемые материалы.

## Аргументы командной строки

```bash
python PIPI.py --config path/to/config.json
python PIPI.py --scan-only
python PIPI.py --list-plugins
python PIPI.py --no-plugins
```

`--scan-only` индексирует музыкальную папку и завершает работу. `--config` задаёт путь к другому JSON-файлу.

## Сборка EXE в Windows

```powershell
python -m pip install -r requirements-dev.txt
python -m PyInstaller PIPI.spec --clean --noconfirm
```

Либо запустите `build.bat`. Готовый файл появится в `dist/`. Для внешних плагинов папка `plugins/` должна находиться рядом с EXE.

## Тесты

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Тесты проверяют валидацию и восстановление настроек, сохранение громкости `0%`, Unicode-поиск и буквальный поиск по `%` и `_`, миграцию старой базы SQLite, учёт фактически прослушанного времени, безопасное сканирование при ошибках доступа, проверку URL и очистку плагинов при неудачной загрузке. Они не заменяют проверку воспроизведения на реальном аудиоустройстве.

## Структура проекта

```text
PIPI.py                 Точка входа и CLI
pipi/
  config.py             Проверка и сохранение настроек
  database.py           Потокобезопасная SQLite-база
  library.py            Сканер аудиофайлов и метаданных
  player.py             Воспроизведение через Pygame и FFmpeg
  downloader.py         Загрузчик yt-dlp с проверкой TLS
  cover.py              Обложки и кэш
  visualizer.py         FFT-визуализатор с ограничением памяти
  plugin_api.py         Публичный API плагинов
  plugin_manager.py     Поиск, загрузка и управление плагинами
  ui.py                 Интерфейс Textual
plugins/
  example_tools.py      Пример плагина
tests/                  Автоматические тесты
.github/workflows/      Проверка тестов на Windows и Linux
```

## Лицензия

MIT. См. файл [LICENSE](LICENSE).

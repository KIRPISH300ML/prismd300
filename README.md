# prismd300 (`rgbd`)

Лёгкий фоновый демон (`rgbd`), stdlib-only CLI (`rgbd-ctl`) и плагин-виджет для **Noctalia Shell v5** для управления ARGB-подсветкой ПК под Linux (Arch / CachyOS, Wayland, Niri) через **OpenRGB SDK** и **matugen**.

---

## Возможности

- **Минимальное потребление ресурсов (~15–17 МБ RAM):** Python 3 + `openrgb-python` в локальном `.venv`, без `watchdog` и тяжёлых GUI-фреймворков в фоне.
- **Неблокирующая архитектура:** `asyncio` Unix-сокет (`$XDG_RUNTIME_DIR/rgbd.sock`) + один выделенный worker-поток для OpenRGB SDK с автопереподключением, дообнаружением устройств после старта сервера и LED гамма-коррекцией.
- **9 встроенных эффектов:**
  - `static_theme` (**Static**) — статичный цвет (тема `matugen` или свой цвет + насыщенность)
  - `breathing` (**Breathing**) — плавное дыхание между двумя цветами (`Color 1` ↔ `Color 2`)
  - `rainbow` (**Rainbow**) — радужная волна
  - `theme_wave` (**Wave**) — плавная 3-цветная волна (`Color 1` → `Color 2` → `Color 3`)
  - `comet` (**Comet**) — бегущая комета с настраиваемой скоростью и длиной хвоста
  - `sparkle` (**Sparkle**) — мягкое мерцание «звёзд» поверх базового цвета
  - `audio` (**Music**) — светомузыка в реальном времени через PipeWire (`parec @DEFAULT_MONITOR@`; захват звука активен **только** при выбранном режиме `Music`, 0% CPU в остальных режимах)
  - `garland` (**Garland**) — 4-канальная новогодняя гирлянда с фиксированными классическими лампочками
  - `fire` (**Fire**) — уютное мерцание камина с фиксированной тёплой палитрой
- **Интеграция с `matugen`:** синхронизация с палитрой обоев через `post_hook` (и fallback-проверка `mtime`), выбор любой из 4 ролей темы (`primary`, `secondary`, `accent`, `highlight`).
- **Подевайсное управление:** включение/отключение отдельных контроллеров и индивидуальные настройки (режим, яркость, цвет) прямо из попапа или CLI с сохранением в `~/.cache/rgbd/state.json`.

---

## Зависимости

- `openrgb` (`sudo pacman -S openrgb`)
- `python` >= 3.11
- `noctalia` >= 5.8 (для виджета на панели)
- `matugen` (опционально — для динамических цветов из обоев)
- `pipewire-pulse` / `parec` (опционально — для режима `Music`)

---

## Установка

### Вариант 1 — Автоматическая установка (`install.sh`)

```bash
sudo pacman -S openrgb
git clone https://github.com/KIRPISH300ML/prismd300.git ~/Projects/rgbd
cd ~/Projects/rgbd
chmod +x install.sh
./install.sh
```

Скрипт сам создаст `.venv`, установит `openrgb-python`, сделает симлинк `rgbd-ctl` в `~/.local/bin/`, скопирует `config.toml`, настроит и запустит `systemd --user` юниты (`openrgb.service`, `rgbd.service`) и подключит плагин `local/rgbd` в Noctalia.

---

### Вариант 2 — Ручная установка (пошагово)

1. **Клонировать репозиторий и создать `.venv`:**
   ```bash
   sudo pacman -S openrgb
   git clone https://github.com/KIRPISH300ML/prismd300.git ~/Projects/rgbd
   cd ~/Projects/rgbd
   python3 -m venv .venv
   .venv/bin/pip install -e .
   ```

2. **Установить CLI-утилиту `rgbd-ctl`:**
   ```bash
   mkdir -p ~/.local/bin
   chmod +x ~/Projects/rgbd/rgbd/cli.py
   ln -sf ~/Projects/rgbd/rgbd/cli.py ~/.local/bin/rgbd-ctl
   ```
   *(Убедитесь, что `~/.local/bin` есть в вашем `$PATH`.)*

3. **Создать конфиг демона:**
   ```bash
   mkdir -p ~/.config/rgbd
   cp ~/Projects/rgbd/config.example.toml ~/.config/rgbd/config.toml
   ```

4. **Подключить и запустить `systemd --user` юниты:**
   ```bash
   mkdir -p ~/.config/systemd/user
   ln -sf ~/Projects/rgbd/systemd/openrgb.service ~/.config/systemd/user/
   ln -sf ~/Projects/rgbd/systemd/rgbd.service ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now openrgb.service rgbd.service
   ```

5. **Подключить плагин-виджет в Noctalia Shell v5:**
   ```bash
   mkdir -p ~/.local/share/noctalia/plugins/local
   ln -sfn ~/Projects/rgbd/noctalia-plugin ~/.local/share/noctalia/plugins/local/rgbd
   noctalia msg plugins enable local/rgbd
   ```

---

## Обязательная настройка после установки

### 1. OpenRGB и размеры ARGB-зон (`sizes.ors`)

Протокол **5V 3-pin ARGB** однонаправленный — OpenRGB не может аппаратно определить количество диодов на разъёмах материнской платы (`ADD_GEN2`, `JRAINBOW`, `D_LED` и т.п.), поэтому по умолчанию размер зоны часто равен `0`.

1. Один раз запустите GUI `openrgb` (можно при запущенном `openrgb.service` или временно остановив его).
2. Убедитесь, что все устройства (ОЗУ, материнская плата, контроллеры) определились.
   - Для подсветки ОЗУ/материнки по SMBus может потребоваться модуль ядра `i2c-dev` и udev-правила из пакета `openrgb` (после установки пакета может понадобиться перелогин).
   - Если ARGB-вентиляторы подключены к корпусному хабу с кнопкой LED, подключите кабель синхронизации хаба к 5V ARGB-разъёму материнки и переведите хаб в режим управления с материнской платы (обычно удержанием кнопки LED на корпусе ~3 сек).
3. Для каждой ARGB-зоны укажите число диодов:
   - при подключении через параллельный сплиттер/хаб — количество диодов **одного** вентилятора (обычно 8–24);
   - при последовательном подключении (daisy-chain) — **суммарное** число диодов.
4. OpenRGB автоматически сохранит размеры в `~/.config/OpenRGB/sizes.ors`, и при последующих запусках `openrgb.service` они подхватятся сами.
5. Перезапустите `rgbd.service` и проверьте статус:
   ```bash
   systemctl --user restart rgbd.service
   rgbd-ctl status
   ```

### 2. Подключение `matugen`

Добавьте блок из [matugen/config.snippet.toml](matugen/config.snippet.toml) в ваш `~/.config/matugen/config.toml`:

```toml
[templates.rgbd]
input_path = "~/Projects/rgbd/matugen/rgbd.json.template"
output_path = "~/.cache/rgbd/palette.json"
post_hook = "rgbd-ctl reload || true"
```

После этого один раз прогоните `matugen` на ваших текущих обоях (например, `matugen image /path/to/wallpaper.jpg`), чтобы сгенерировалась палитра `~/.cache/rgbd/palette.json`. В дальнейшем цвета будут обновляться автоматически при каждой смене обоев.

### 3. Добавление виджета на панель Noctalia

Откройте настройки панели в **Noctalia Shell** и добавьте виджет **`local/rgbd:bar`** в нужную секцию бара (или добавьте запись в конфиг Noctalia).

---

## Управление

### Кнопка виджета на панели Noctalia

На панели отображается иконка палитры и текущая яркость в процентах (или `off`, если демон остановлен).

| Действие | Результат |
| :--- | :--- |
| **ЛКМ (левый клик)** | Открыть / закрыть всплывающее окно управления |
| **СКМ (средний клик)** | Быстро включить / выключить `Matugen Sync` |
| **ПКМ (правый клик)** | Принудительно перечитать палитру `matugen` (`rgbd-ctl reload`) |

### Всплывающее окно (попап)

- **Заголовок:** показывает статус (`3/3 on`, `waiting OpenRGB`, `dry-run` или `offline`) и кнопку закрытия (`×`).
- **Effect (`<Текущий эффект> ▾ / ▴`):** сворачиваемый селектор всех 9 эффектов в сетке 3×3. При клике на стрелочку список раскрывается или полностью сворачивается.
- **Brightness:** глобальный ползунок яркости (0–100%, программное масштабирование).
- **Настройки выбранного эффекта (показываются сразу под яркостью):**
  - **Static:** градиентная полоса спектра + ползунок `Hue` (0–360°) + `Saturation` (0–100%).
  - **Breathing:** `Color 1`, `Color 2`, `Speed (Hz)`.
  - **Rainbow:** `Speed`, `Wave Spread`.
  - **Wave:** `Color 1`, `Color 2`, `Color 3`, `Speed`.
  - **Comet:** `Head Color`, `Tail Color`, `Speed (LED/s)`, `Tail Length`.
  - **Sparkle:** `Base Color`, `Sparkle Color`, `Twinkle Speed`.
  - **Music:** `Low / Base Color`, `Peak / Beat Color`, `Sensitivity`.
  - **Garland:** `Blink Speed` (фиксированные новогодние цвета).
  - **Fire:** `Flame Speed` (фиксированные цвета огня).
  - *Примечание:* перемещение любого цветового ползунка автоматически выключает `Matugen Sync`, чтобы выбранный цвет применился сразу.
- **Matugen Sync** *(отображается только для эффектов, использующих палитру; скрывается в `Garland`, `Fire`, `Rainbow`)*:
  - **Тумблер `Matugen Sync`:** переключает между палитрой из обоев (`matugen`) и вашими ручными цветами (`custom`).
  - **Кнопка `Reload`:** немедленно перечитывает `~/.cache/rgbd/palette.json` с диска.
  - **4 цветных кружка (`1`–`4`):** 4 роли вашей текущей темы `matugen` (`primary`, `secondary`, `accent`, `highlight`). Клик по любому включает `Matugen Sync` и выбирает эту роль основной.
- **Кнопка `Devices (N/M) ›`:** открывает подменю устройств:
  - Напротив каждого устройства есть **тумблер вкл/выкл** (выключенное устройство гасится в `#000000`) и кнопка **`Tune ›`**.
  - Внутри **`Tune ›`** можно задать индивидуальный эффект (`Global` или свой), яркость, цвет и порядок каналов **`Channel Order: RGB / GRB`** (полезно для материнок вроде ASRock Polychrome USB, где OpenRGB отключает аппаратный `RGSwap` в режиме `Direct`), либо сбросить всё кнопкой **`Reset Device to Global`**.
- **Кнопка `Refresh`:** заново запрашивает состояние у демона (`rgbd-ctl status --json`) и обновляет данные в окне (полезно, если состояние менялось из терминала или перезапускался `openrgb.service`).

---

## CLI (`rgbd-ctl`)

Утилита написана строго на стандартной библиотеке Python и запускается мгновенно:

```bash
# Статус (текстом или в JSON)
rgbd-ctl status
rgbd-ctl status --json

# Выбор эффекта
rgbd-ctl mode <static_theme|breathing|rainbow|theme_wave|comet|sparkle|audio|garland|fire>

# Яркость (0..100)
rgbd-ctl brightness 75

# Ручной выбор цветов (автоматически выключает sync, если не передан --keep-sync)
rgbd-ctl color "#ff3b30"
rgbd-ctl color "#00d4ff" --secondary "#ff00aa" --accent "#ffcc00"

# Синхронизация с matugen и выбор роли палитры
rgbd-ctl sync toggle          # или on / off
rgbd-ctl role primary         # primary | secondary | accent | highlight
rgbd-ctl reload               # перечитать palette.json немедленно

# Настройка параметров эффектов на лету
rgbd-ctl param audio sensitivity 1.5
rgbd-ctl param comet speed 14
rgbd-ctl param comet reset

# Подевайсное управление (по индексу 0, 1, 2 или по id, например ene_dram:0)
rgbd-ctl device 0 disable
rgbd-ctl device 0 enable
rgbd-ctl device 1 brightness 50       # или inherit
rgbd-ctl device 1 mode breathing      # или inherit
rgbd-ctl device 1 color "#00d4ff"     # или inherit
rgbd-ctl device 2 order grb           # rgb | grb | rbg | gbr | brg | bgr
rgbd-ctl device 1 reset

# Остановка демона
rgbd-ctl quit
```

---

## Структура проекта

```text
prismd300/
├── install.sh                   # быстрая установка
├── pyproject.toml               # зависимости (openrgb-python)
├── config.example.toml          # шаблон ~/.config/rgbd/config.toml
├── rgbd/
│   ├── config.py                # загрузка TOML и разрешение путей ($XDG_RUNTIME_DIR)
│   ├── palette.py               # палитра matugen, кастомные цвета, mtime
│   ├── rgb_backend.py           # OpenRGB SDK backend + DryRunBackend + LED gamma
│   ├── daemon.py                # asyncio Unix-сокет сервер + worker-поток
│   ├── cli.py                   # быстрый CLI rgbd-ctl (строго stdlib)
│   └── effects/                 # 9 встроенных эффектов + template_effect.py
├── matugen/
│   ├── rgbd.json.template       # шаблон палитры для matugen
│   └── config.snippet.toml      # сниппет для ~/.config/matugen/config.toml
├── systemd/
│   ├── openrgb.service
│   └── rgbd.service
└── noctalia-plugin/
    ├── plugin.toml
    ├── widget.luau
    └── panel.luau
```

## Добавление своего эффекта

Скопируйте `rgbd/effects/template_effect.py`, реализуйте `render(self, ctx)` и зарегистрируйте класс в `rgbd/effects/__init__.py`.

# MLBB Boost Telegram Bot

Telegram-бот для бустинга Mobile Legends на **aiogram 3.x**. Вся логика в одном файле.

## Быстрый старт

```bash
copy .env.example .env
pip install -r requirements.txt
python bot.py
```

## .env

| Переменная | Описание |
|---|---|
| `BOT_TOKEN` | Токен от @BotFather |
| `ADMIN_CHAT_ID` | Chat ID для уведомлений об оплате |
| `BOOSTER_GROUP_ID` | ID группы бустеров |
| `KASPI_CARD_NUMBER` | Номер карты Kaspi |

## Структура

```
bot.py          ← весь код бота
photos/         ← баннеры (создаются автоматически при первом запуске)
.env            ← конфиг
bot.db          ← SQLite (создаётся автоматически)
```

Замените файлы в `photos/` на свои баннеры:
`main_menu.jpg`, `order.jpg`, `payment.jpg`, `profile.jpg`, `top_boosters.jpg`, `reviews.jpg`, `bonus.jpg`

## Цены (placeholder)

- Ранг: **500 KZT** за каждый тир
- Звёзды: **200 KZT** за звезду
- MPP: **100 KZT** за очко

Измените значения в классе `Settings` в `bot.py`.

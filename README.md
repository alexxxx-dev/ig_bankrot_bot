# ig_bankrot_bot

Небольшой бот для Instagram Direct.

Что делает:
- собирает usernames из файла с комментариями;
- отправляет сообщения по списку;
- может слушать входящие сообщения и пересылать уведомления в Telegram.

Запуск:

```bash
pip install -r requirements.txt
python extract_usernames.py
python bot.py
```

Перед стартом нужно заполнить `config.json` своими данными.

import json
import telebot
import logging
from datetime import datetime, timedelta
import time
import re
import threading
import requests
from config import TELEGRAM_TOKEN, CHANNEL_ID, DA_MIN_AMOUNT, ADMIN_USERNAMES, INVITE_LINK_EXPIRATION, DA_ACCESS_TOKEN
from bot import DB_FILE, TARIFFS, register_bot_handlers

logging.basicConfig(
    filename="webhook.log",
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)

bot = telebot.TeleBot(TELEGRAM_TOKEN)
register_bot_handlers(bot)

USE_POLLING = True

if USE_POLLING:
    def polling_thread():
        import time
        while True:
            try:
                bot.polling(none_stop=True, timeout=20)
            except Exception as e:
                logging.error(f"Polling crashed: {e}")
                time.sleep(5)
    threading.Thread(target=polling_thread, daemon=True).start()

def load_payments():
    try:
        with open(DB_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as e:
        logging.error(f"Ошибка загрузки платежей: {e}")
        return {}

def save_payments(data):
    try:
        with open(DB_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logging.error(f"Ошибка сохранения платежей: {e}")


def fetch_donations():
    """Получить список донатов через DonationAlerts API."""
    url = "https://www.donationalerts.com/api/v1/alerts/donations"
    headers = {
        "Authorization": f"Bearer {DA_ACCESS_TOKEN}"
    }
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        logging.error(f"Ошибка при получении донатов через API: {e}")
        return None

def process_donations():
    """Обработка новых донатов."""
    try:
        payments = load_payments()
        data = fetch_donations()
        if not data or 'data' not in data:
            logging.warning("Нет данных о донатах из API")
            return
        donations = data['data']
        for donation in donations:
            comment = donation.get('comment', '')
            amount = float(donation.get('amount', 0))
            if amount < DA_MIN_AMOUNT:
                continue
            match = re.search(r'@(\w+)', comment)
            if not match:
                continue
            username = match.group(1).lower()
            label_key = None
            payment = None
            for label, pay in payments.items():
                if pay.get('username', '').lower() == username and pay.get('status') == 'waiting':
                    payment = pay
                    label_key = label
                    break
            if not payment:
                continue
            tariff_key = payment['tariff']
            if tariff_key not in TARIFFS:
                logging.error(f"❗ Неизвестный тариф: {tariff_key}")
                continue
            if payment.get('status') == 'paid':
                continue
            now = datetime.now()
            payment['status'] = 'paid'
            payment['paid_at'] = now.isoformat()
            tariff_days = TARIFFS[tariff_key]['days']
            payment['expires_at'] = (now + timedelta(days=tariff_days)).isoformat()
            save_payments(payments)
            try:
                expire_date = int(time.time()) + INVITE_LINK_EXPIRATION
                invite_link = bot.create_chat_invite_link(CHANNEL_ID, member_limit=1, expire_date=expire_date)
                bot.send_message(payment['user_id'], f"Ваша ссылка для вступления в канал: {invite_link.invite_link}")
                logging.info(f"✅ Отправлена инвайт-ссылка пользователю {payment['user_id']}")
            except Exception as e:
                logging.warning(f"⚠️ Ошибка при создании или отправке инвайт-ссылки: {e}")
            admin_msg = f"💰 Новый платёж от @{username} на сумму {amount} ₽"
            for admin_username in ADMIN_USERNAMES:
                admin_user_id = None
                for pay in payments.values():
                    if pay.get('username', '').lower() == admin_username.lower():
                        admin_user_id = pay.get('user_id')
                        break
                if admin_user_id:
                    try:
                        bot.send_message(admin_user_id, admin_msg)
                    except Exception as e:
                        logging.warning(f"⚠️ Не удалось отправить сообщение админу {admin_username}: {e}")
                else:
                    logging.warning(f"⚠️ Не найден user_id для админа @{admin_username}")
    except Exception as e:
        logging.error(f"Ошибка в process_donations: {e}")

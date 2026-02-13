import asyncio
import nest_asyncio
import os
import datetime
from flask import Flask
from threading import Thread
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    ContextTypes,
    CommandHandler,
    MessageHandler,
    filters,
    ConversationHandler
)

# --- 1. WEB SUNUCUSU (Botun kapanmaması için) ---
flask_app = Flask('')

@flask_app.route('/')
def home():
    return "İtiraf Botu (Manuel Mod) Aktif!"

def run_flask():
    port = int(os.environ.get("PORT", 8080))
    flask_app.run(host='0.0.0.0', port=port)

def keep_alive():
    t = Thread(target=run_flask)
    t.start()

# --- 2. AYARLAR ---
nest_asyncio.apply()

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")

# GRUP VE ADMIN ID'LERİ (Bunları mutlaka güncelle)
# Botun bu grupta ADMIN olması gerekir (üye listesini görmek için)
AUTHORIZED_GROUP_ID = int(os.environ.get("GROUP_ID", "-100xxxxxxx")) 
ADMIN_ID = int(os.environ.get("ADMIN_ID", "123456789")) 

# --- 3. MANUEL KÜFÜR LİSTESİ ---
# Buraya istediğin kelimeleri ekleyebilirsin. Küçük harfle yaz.
YASAKLI_KELIMELER = [
    "mk", "aq", "amk", "oç", "piç", "yavşak", "siktir", 
    "sik", "yarrak", "kaşar", "orospu", "göt", "amcık", 
    "aptal", "gerizekalı", "salak", "mal"
]

# Durumlar
RUMUZ_BEKLE, ITIRAF_BEKLE = range(2)

# Hafıza
last_usage = {}   # {user_id: datetime}
confession_logs = [] # Admin logları

# --- 4. YARDIMCI FONKSİYONLAR ---

async def is_member(user_id, bot):
    """Kullanıcının grupta olup olmadığını kontrol eder."""
    try:
        member = await bot.get_chat_member(AUTHORIZED_GROUP_ID, user_id)
        if member.status in ['left', 'kicked', 'banned']:
            return False
        return True
    except Exception as e:
        print(f"Üyelik kontrol hatası (Bot grupta admin mi?): {e}")
        return False

def clean_text_manual(text):
    """Metni manuel listedeki kelimelere göre sansürler."""
    text_lower = text.lower()
    cleaned_text = text # Orijinal (büyük/küçük harf korunsun diye kopyalıyoruz)
    
    for yasakli in YASAKLI_KELIMELER:
        # Basit değiştirme mantığı
        if yasakli in text_lower:
            # Sansürlü halini hazırla (örn: siktir -> s***ir)
            sansurlu = yasakli[0] + "*" * (len(yasakli) - 1)
            # Python replace büyük/küçük harf duyarlıdır, o yüzden basit bir replace yapıyoruz
            # (Daha gelişmişi için regex gerekir ama bu iş görür)
            cleaned_text = cleaned_text.replace(yasakli, sansurlu)
            cleaned_text = cleaned_text.replace(yasakli.upper(), sansurlu)
            cleaned_text = cleaned_text.replace(yasakli.capitalize(), sansurlu)
            
    return cleaned_text

# --- 5. KOMUTLAR ---

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private":
        return
    await update.message.reply_text(
        "👋 **İtiraf Botuna Hoş Geldin!**\n\n"
        "Sadece grup üyeleri itiraf gönderebilir.\n"
        "Başlamak için: /itiraf yaz.",
        parse_mode='Markdown'
    )

# --- KONUŞMA AKIŞI ---

async def itiraf_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    
    # 1. Sadece Özel Mesajda
    if update.effective_chat.type != "private":
        return ConversationHandler.END

    # 2. Grup Üyeliği Kontrolü
    if not await is_member(user.id, context.bot):
        await update.message.reply_text("⛔ Üzgünüm, bu botu sadece özel grup üyeleri kullanabilir.")
        return ConversationHandler.END

    # 3. 1 Saat Kuralı
    now = datetime.datetime.now()
    if user.id in last_usage:
        diff = now - last_usage[user.id]
        if diff.total_seconds() < 3600: # 1 saat
            kalansure = int((3600 - diff.total_seconds()) / 60)
            await update.message.reply_text(f"⏳ Hız sınırı! {kalansure} dakika sonra tekrar gel.")
            return ConversationHandler.END

    await update.message.reply_text(
        "🤫 **İtiraf Modu**\n\n"
        "Önce bu itiraf için bir **Rumuz (Takma Ad)** belirle:\n"
        "(İptal için /iptal yaz)"
    )
    return RUMUZ_BEKLE

async def receive_rumuz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rumuz = update.message.text
    if len(rumuz) > 20:
        await update.message.reply_text("⚠️ Rumuz çok uzun (max 20 karakter). Kısa bir şey yaz:")
        return RUMUZ_BEKLE

    context.user_data['rumuz'] = rumuz
    await update.message.reply_text(
        f"✅ Rumuz: **{rumuz}**\n\n"
        "Şimdi itirafını yaz gönder. (Küfür filtresi devrede!)",
        parse_mode='Markdown'
    )
    return ITIRAF_BEKLE

async def receive_itiraf(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw_text = update.message.text
    user = update.effective_user
    rumuz = context.user_data.get('rumuz', 'Anonim')
    
    # Manuel Temizleme
    clean_text = clean_text_manual(raw_text)

    # Gruba Gönder
    try:
        group_msg = (
            f"📢 **YENİ İTİRAF**\n\n"
            f"🎭 **Rumuz:** {rumuz}\n"
            f"💬 **İtiraf:**\n{clean_text}\n"
        )
        await context.bot.send_message(chat_id=AUTHORIZED_GROUP_ID, text=group_msg)
        
        # Kayıt Tut (Admin için)
        last_usage[user.id] = datetime.datetime.now()
        
        log = {
            "time": datetime.datetime.now().strftime("%H:%M"),
            "user": f"{user.first_name} (@{user.username})",
            "id": user.id,
            "rumuz": rumuz,
            "raw": raw_text,
            "clean": clean_text
        }
        confession_logs.append(log)
        if len(confession_logs) > 50: confession_logs.pop(0)

        await update.message.reply_text("✅ İtirafın gruba iletildi!")
        
    except Exception as e:
        await update.message.reply_text(f"❌ Gönderim hatası: {e}\n(Botun grupta yazma yetkisi var mı?)")

    return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("❌ İptal edildi.")
    return ConversationHandler.END

# --- 6. ADMIN PANELİ ---

async def admin_getir(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return 
    
    if not confession_logs:
        await update.message.reply_text("📭 Liste boş.")
        return

    text = "🕵️‍♂️ **SON İTİRAFLAR**\n\n"
    for log in reversed(confession_logs[-10:]):
        text += (
            f"⏰ {log['time']} | 👤 {log['user']} ({log['id']})\n"
            f"🎭 {log['rumuz']}\n"
            f"📝 {log['raw']}\n" # Admin orijinali görür
            f"➖➖➖➖➖➖➖➖\n"
        )
    
    if len(text) > 4000: text = text[:4000]
    await update.message.reply_text(text)

# --- 7. MAIN ---

async def main():
    keep_alive()
    application = ApplicationBuilder().token(TELEGRAM_TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[CommandHandler('itiraf', itiraf_start)],
        states={
            RUMUZ_BEKLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_rumuz)],
            ITIRAF_BEKLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_itiraf)],
        },
        fallbacks=[CommandHandler('iptal', cancel)]
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("getir", admin_getir))
    application.add_handler(conv_handler)

    print("Manuel İtiraf Botu Başlatılıyor...")
    await application.initialize()
    await application.start()
    await application.updater.start_polling(drop_pending_updates=True)
    
    while True:
        await asyncio.sleep(3600)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        print(f"Hata: {e}")
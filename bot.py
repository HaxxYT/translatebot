import discord
from discord import app_commands
from discord.ext import commands
import json
import os
from deep_translator import GoogleTranslator
from langdetect import detect, DetectorFactory
import asyncio

# Ensure consistent language detection results
DetectorFactory.seed = 0

# Supported languages (ISO 639-1 codes)
SUPPORTED_LANGS = {
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "pt": "Portuguese",
    "en": "English"
}

# Map language names to codes for the /translate command
LANG_CHOICES = {
    "English": "en",
    "German": "de",
    "French": "fr",
    "Spanish": "es",
    "Portuguese": "pt"
}

# Persistent storage for channels with auto-translation enabled
DATA_FILE = "translation_channels.json"

def load_channels():
    """Load list of channel IDs from JSON file."""
    if not os.path.exists(DATA_FILE):
        return []
    with open(DATA_FILE, "r") as f:
        return json.load(f)

def save_channels(channels):
    """Save list of channel IDs to JSON file."""
    with open(DATA_FILE, "w") as f:
        json.dump(channels, f, indent=4)

class TranslateBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.messages = True
        super().__init__(command_prefix="!", intents=intents)
        self.translation_channels = load_channels()

    async def setup_hook(self):
        await self.tree.sync()
        print(f"Logged in as {self.user} (ID: {self.user.id})")
        print("Slash commands synced.")

bot = TranslateBot()

# ---------- Helper: translation (runs in executor to avoid blocking) ----------
def _sync_translate(text, target_lang):
    """Synchronous translation using deep-translator."""
    try:
        translator = GoogleTranslator(source="auto", target=target_lang)
        return translator.translate(text)
    except Exception as e:
        print(f"Translation error: {e}")
        return None

async def translate_text(text, target_lang):
    """Asynchronous wrapper for translation."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _sync_translate, text, target_lang)

# ---------- Helper: language detection ----------
def _sync_detect(text):
    """Synchronous language detection."""
    try:
        lang = detect(text)
        # Only return if it's one of our supported languages
        return lang if lang in SUPPORTED_LANGS else None
    except:
        return None

async def detect_language(text):
    """Asynchronous wrapper for language detection."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _sync_detect, text)

# ---------- Slash Commands ----------
@bot.tree.command(name="translationchannelset", description="Enable auto-translation in this channel (English ↔ other supported languages)")
@app_commands.default_permissions(manage_channels=True)
async def translationchannelset(interaction: discord.Interaction):
    channel_id = interaction.channel_id
    if channel_id in bot.translation_channels:
        await interaction.response.send_message("✅ Auto-translation is already enabled in this channel.", ephemeral=True)
        return
    bot.translation_channels.append(channel_id)
    save_channels(bot.translation_channels)
    await interaction.response.send_message("✅ Auto-translation **enabled** in this channel. Messages in German, French, Spanish, or Portuguese will be replied to in English.", ephemeral=True)

@bot.tree.command(name="translationchannelremove", description="Disable auto-translation in this channel")
@app_commands.default_permissions(manage_channels=True)
async def translationchannelremove(interaction: discord.Interaction):
    channel_id = interaction.channel_id
    if channel_id not in bot.translation_channels:
        await interaction.response.send_message("⚠️ Auto-translation is not enabled in this channel.", ephemeral=True)
        return
    bot.translation_channels.remove(channel_id)
    save_channels(bot.translation_channels)
    await interaction.response.send_message("❌ Auto-translation **disabled** in this channel.", ephemeral=True)

@bot.tree.command(name="translate", description="Translate any text to one of the supported languages")
@app_commands.describe(text="The text to translate", target="The language you want to translate into")
@app_commands.choices(target=[app_commands.Choice(name=name, value=value) for name, value in LANG_CHOICES.items()])
async def translate(interaction: discord.Interaction, text: str, target: app_commands.Choice[str]):
    await interaction.response.defer(ephemeral=False)
    translated = await translate_text(text, target.value)
    if not translated:
        await interaction.followup.send("❌ Translation failed. Please try again later.")
        return
    await interaction.followup.send(f"**{target.name}:** {translated}")

# ---------- Auto-translation on messages ----------
@bot.event
async def on_message(message: discord.Message):
    # Ignore bots, commands, and empty messages
    if message.author.bot or not message.content.strip():
        return

    # Process commands normally (so ! prefix still works if someone uses it)
    await bot.process_commands(message)

    # Only auto-translate in channels that have been set
    if message.channel.id not in bot.translation_channels:
        return

    # Detect source language
    detected_lang = await detect_language(message.content)
    if not detected_lang or detected_lang == "en":
        # Not one of our supported languages, or already English → ignore
        return

    # Translate to English (primary language)
    translated_text = await translate_text(message.content, "en")
    if not translated_text:
        return

    # Reply with the translated message
    try:
        await message.reply(f"💬 **Translated from {SUPPORTED_LANGS.get(detected_lang, detected_lang)}:**\n{translated_text}")
    except discord.Forbidden:
        print(f"Cannot reply in channel {message.channel.id} – missing permissions.")
    except Exception as e:
        print(f"Unexpected error while replying: {e}")

# ---------- Run the bot ----------
if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise ValueError("DISCORD_TOKEN environment variable not set.")
    bot.run(token)

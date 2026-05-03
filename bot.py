import discord
from discord import app_commands
from discord.ext import commands
import json
import os
from deep_translator import GoogleTranslator
from langdetect import detect, DetectorFactory
import asyncio

DetectorFactory.seed = 0

SUPPORTED_LANGS = {
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "pt": "Portuguese",
    "en": "English"
}

LANG_CODES = {
    "german": "de",
    "french": "fr",
    "spanish": "es",
    "portuguese": "pt",
    "english": "en"
}

DATA_FILE = "channel_data.json"   # stores both enabled and target language

def load_data():
    if not os.path.exists(DATA_FILE):
        return {}
    with open(DATA_FILE, "r") as f:
        return json.load(f)

def save_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=4)

class TranslateBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.messages = True
        super().__init__(command_prefix="!", intents=intents)
        self.channel_data = load_data()  # {channel_id: {"enabled": bool, "target": "de"/"fr"/...}}

    async def setup_hook(self):
        await self.tree.sync()
        print(f"Logged in as {self.user}")

bot = TranslateBot()

# ---------- Translation helpers ----------
def _sync_translate(text, target_lang):
    try:
        return GoogleTranslator(source="auto", target=target_lang).translate(text)
    except Exception as e:
        print(f"Translation error: {e}")
        return None

async def translate_text(text, target_lang):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _sync_translate, text, target_lang)

def _sync_detect(text):
    try:
        lang = detect(text)
        return lang if lang in SUPPORTED_LANGS else None
    except:
        return None

async def detect_language(text):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _sync_detect, text)

# ---------- Slash commands ----------
@bot.tree.command(name="autotranslate_enable", description="Enable auto-translation in this channel")
@app_commands.default_permissions(manage_channels=True)
async def autotranslate_enable(interaction: discord.Interaction):
    cid = str(interaction.channel_id)
    if cid not in bot.channel_data:
        bot.channel_data[cid] = {"enabled": False, "target": None}
    bot.channel_data[cid]["enabled"] = True
    save_data(bot.channel_data)
    await interaction.response.send_message("✅ Auto‑translation **enabled** in this channel.\n"
                                            "Use `/targetlang set` to choose what English gets translated to.", ephemeral=True)

@bot.tree.command(name="autotranslate_disable", description="Disable auto-translation in this channel")
@app_commands.default_permissions(manage_channels=True)
async def autotranslate_disable(interaction: discord.Interaction):
    cid = str(interaction.channel_id)
    if cid in bot.channel_data and bot.channel_data[cid].get("enabled"):
        bot.channel_data[cid]["enabled"] = False
        save_data(bot.channel_data)
        await interaction.response.send_message("❌ Auto‑translation **disabled** in this channel.", ephemeral=True)
    else:
        await interaction.response.send_message("⚠️ Auto‑translation was not enabled here.", ephemeral=True)

@bot.tree.command(name="targetlang_set", description="Set which language English messages are translated to")
@app_commands.default_permissions(manage_channels=True)
@app_commands.describe(language="Target language for English messages")
@app_commands.choices(language=[
    app_commands.Choice(name="German", value="de"),
    app_commands.Choice(name="French", value="fr"),
    app_commands.Choice(name="Spanish", value="es"),
    app_commands.Choice(name="Portuguese", value="pt")
])
async def targetlang_set(interaction: discord.Interaction, language: app_commands.Choice[str]):
    cid = str(interaction.channel_id)
    if cid not in bot.channel_data:
        bot.channel_data[cid] = {"enabled": False, "target": None}
    bot.channel_data[cid]["target"] = language.value
    save_data(bot.channel_data)
    await interaction.response.send_message(f"🎯 English messages will now be translated to **{language.name}**.\n"
                                            f"*(Auto‑translation must be enabled with `/autotranslate_enable`)*", ephemeral=True)

@bot.tree.command(name="targetlang_remove", description="Stop translating English messages in this channel")
@app_commands.default_permissions(manage_channels=True)
async def targetlang_remove(interaction: discord.Interaction):
    cid = str(interaction.channel_id)
    if cid in bot.channel_data and bot.channel_data[cid].get("target"):
        bot.channel_data[cid]["target"] = None
        save_data(bot.channel_data)
        await interaction.response.send_message("🗑️ English messages will no longer be translated here.", ephemeral=True)
    else:
        await interaction.response.send_message("ℹ️ No target language was set for this channel.", ephemeral=True)

@bot.tree.command(name="translate", description="Translate any text to a supported language")
@app_commands.describe(text="Text to translate", target="Target language")
@app_commands.choices(target=[
    app_commands.Choice(name="English", value="en"),
    app_commands.Choice(name="German", value="de"),
    app_commands.Choice(name="French", value="fr"),
    app_commands.Choice(name="Spanish", value="es"),
    app_commands.Choice(name="Portuguese", value="pt")
])
async def translate_cmd(interaction: discord.Interaction, text: str, target: app_commands.Choice[str]):
    await interaction.response.defer()
    translated = await translate_text(text, target.value)
    if not translated:
        await interaction.followup.send("❌ Translation failed.")
        return
    await interaction.followup.send(f"**{target.name}:** {translated}")

# ---------- Auto-reply logic ----------
@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.content.strip():
        await bot.process_commands(message)
        return

    # Process commands first
    await bot.process_commands(message)

    cid = str(message.channel.id)
    data = bot.channel_data.get(cid)
    if not data or not data.get("enabled"):
        return  # Auto-translation off for this channel

    detected = await detect_language(message.content)
    if not detected:
        return  # Not one of the 5 languages we support

    target_lang = None
    source_lang_name = SUPPORTED_LANGS.get(detected, detected)

    # Rule: foreign -> English
    if detected != "en":
        target_lang = "en"
        direction = f"from {source_lang_name} to English"
    else:
        # English -> configured target (if any)
        channel_target = data.get("target")
        if channel_target and channel_target in SUPPORTED_LANGS:
            target_lang = channel_target
            direction = f"from English to {SUPPORTED_LANGS[channel_target]}"
        else:
            return  # No target language set for English

    translated = await translate_text(message.content, target_lang)
    if not translated:
        return

    try:
        await message.reply(f"🌐 **Translated {direction}:**\n{translated}")
    except Exception as e:
        print(f"Reply failed: {e}")

# ---------- Run ----------
if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise ValueError("Missing DISCORD_TOKEN env variable")
    bot.run(token)

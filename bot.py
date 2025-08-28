import asyncio
import requests
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
import datetime
import os
from aiogram import Bot, Dispatcher, types, executor
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from functools import lru_cache

TOKEN = "8249208327:AAHNZFBwN7bi9gfQ53P6wue1dqFX3UesAXM"
OPEN_DOTA = "https://api.opendota.com/api"


bot = Bot(token=TOKEN)
dp = Dispatcher(bot)

# ===== Герои =====
@lru_cache(maxsize=1)
def get_heroes_mapping():
    url = f"{OPEN_DOTA}/heroes"
    r = requests.get(url)
    r.raise_for_status()
    heroes = r.json()
    return {hero["id"]: hero["localized_name"] for hero in heroes}

def hero_name(hero_id):
    return get_heroes_mapping().get(hero_id, f"Hero {hero_id}")

# ===== Получение данных =====
def get_player_basic(account_id):
    url = f"{OPEN_DOTA}/players/{account_id}"
    r = requests.get(url)
    r.raise_for_status()
    return r.json()

def get_player_matches(account_id, limit=200):
    url = f"{OPEN_DOTA}/players/{account_id}/matches"
    r = requests.get(url, params={"limit": limit})
    r.raise_for_status()
    return r.json()

def compute_stats(matches):
    df = pd.DataFrame(matches)
    if df.empty:
        return None

    df["win"] = df.apply(lambda r: (r["player_slot"] < 128) == r["radiant_win"], axis=1)

    agg = df.groupby("hero_id").agg(
        games=("match_id", "count"),
        wins=("win", "sum"),
        kills=("kills", "mean"),
        deaths=("deaths", "mean"),
        assists=("assists", "mean"),
    ).reset_index()

    agg["winrate"] = agg["wins"] / agg["games"] * 100
    agg["kda"] = (agg["kills"] + agg["assists"]) / agg["deaths"].clip(lower=1)
    agg = agg.sort_values("games", ascending=False)

    return df, agg

# ===== Графики =====
def plot_winrate_bar(agg):
    plt.figure(figsize=(6,4))
    top = agg.head(10).copy()
    top["hero_name"] = top["hero_id"].map(hero_name)
    sns.barplot(x="hero_name", y="winrate", data=top)
    plt.title("Winrate по героям (топ 10)")
    plt.ylabel("% побед")
    plt.xlabel("Герой")
    plt.xticks(rotation=45, ha="right")
    plt.tight_layout()
    plt.savefig("winrate_bar.png")

def plot_gpm_xpm(df):
    plt.figure(figsize=(6,4))
    plt.scatter(df["gold_per_min"], df["xp_per_min"], alpha=0.5)
    plt.xlabel("GPM")
    plt.ylabel("XPM")
    plt.title("GPM vs XPM")
    plt.tight_layout()
    plt.savefig("gpm_xpm.png")

def plot_kda_winrate(agg):
    plt.figure(figsize=(6,4))
    top = agg.head(10).copy()
    top["hero_name"] = top["hero_id"].map(hero_name)
    sns.heatmap(
        top.pivot("hero_name","wins","winrate").fillna(0),
        annot=True, fmt=".1f", cmap="YlGnBu"
    )
    plt.title("Winrate heatmap (по героям)")
    plt.tight_layout()
    plt.savefig("heatmap.png")

# ===== Форматирование матчей =====
def format_match(row):
    name = hero_name(row["hero_id"])
    result = "✅ Победа" if row["win"] else "❌ Поражение"
    duration = str(datetime.timedelta(seconds=int(row["duration"])))
    kda = f"{row['kills']}/{row['deaths']}/{row['assists']}"
    return f"{name} | {result} | {kda} | {duration}"

# ===== Клавиатуры =====
def main_menu():
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("📊 Моя статистика", callback_data="stats"))
    return kb

def stats_menu(account_id):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("📊 Показать графики", callback_data=f"charts:{account_id}"))
    kb.add(InlineKeyboardButton("📜 Последние матчи", callback_data=f"matches:{account_id}"))
    return kb

# ===== Хендлеры =====
@dp.message_handler(commands=["start"])
async def start(msg: types.Message):
    await msg.answer("Привет! 🎮 Нажми на кнопку ниже:", reply_markup=main_menu())

@dp.callback_query_handler(lambda c: c.data == "stats")
async def ask_id(call: types.CallbackQuery):
    await call.message.answer("Пришли свой Steam32 ID 👤")
    await call.answer()

@dp.message_handler(lambda m: m.text.isdigit())
async def show_stats(msg: types.Message):
    account_id = int(msg.text.strip())
    try:
        player = get_player_basic(account_id)
        nickname = player.get("profile", {}).get("personaname", "Неизвестно")

        matches = get_player_matches(account_id, limit=200)
        df, agg = compute_stats(matches)

        total_games = len(df)
        total_wins = df["win"].sum()
        overall_winrate = total_wins / total_games * 100
        overall_kda = (df["kills"].sum() + df["assists"].sum()) / df["deaths"].clip(lower=1).sum()

        text = (
            f"👤 Игрок: *{nickname}*\n"
            f"🎮 Матчей: {total_games}\n"
            f"✅ Побед: {total_wins}\n"
            f"📊 Winrate: {overall_winrate:.1f}%\n"
            f"⚔️ KDA: {overall_kda:.2f}\n\n"
            f"🔥 Топ герои:\n"
        )
        top = agg.sort_values("winrate", ascending=False).head(5)
        for _, row in top.iterrows():
            name = hero_name(row.hero_id)
            text += f"{name}: {row.winrate:.1f}% WR, игр {row.games}, KDA {row.kda:.2f}\n"

        await msg.answer(text, parse_mode="Markdown", reply_markup=stats_menu(account_id))
    except Exception as e:
        await msg.answer(f"Ошибка: {e}")

@dp.callback_query_handler(lambda c: c.data.startswith("charts"))
async def send_charts(call: types.CallbackQuery):
    account_id = int(call.data.split(":")[1])
    try:
        matches = get_player_matches(account_id, limit=200)
        df, agg = compute_stats(matches)

        plot_winrate_bar(agg)
        plot_gpm_xpm(df)
        plot_kda_winrate(agg)

        charts = ["winrate_bar.png", "gpm_xpm.png", "heatmap.png"]
        for chart in charts:
            with open(chart, "rb") as f:
                await call.message.answer_photo(f)
            os.remove(chart)

        await call.answer()
    except Exception as e:
        await call.message.answer(f"Ошибка: {e}")

@dp.callback_query_handler(lambda c: c.data.startswith("matches"))
async def send_matches(call: types.CallbackQuery):
    account_id = int(call.data.split(":")[1])
    try:
        matches = get_player_matches(account_id, limit=15)
        df, _ = compute_stats(matches)
        matches_text = "\n".join([format_match(row) for _, row in df.iterrows()])
        await call.message.answer("📜 Последние матчи:\n" + matches_text)
        await call.answer()
    except Exception as e:
        await call.message.answer(f"Ошибка: {e}")

# ===== Запуск =====
if __name__ == "__main__":
    from aiogram import executor
    executor.start_polling(dp, skip_updates=True)
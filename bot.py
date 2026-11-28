import os
import sqlite3

import discord
from discord import app_commands
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("TEST_GUILD_ID")
GUILD = discord.Object(id=int(GUILD_ID)) if GUILD_ID else None

KINDS = ["อนิเมะ", "หนัง", "ซีรีส์"]

# ---------- ฐานข้อมูล (ไฟล์ library.db สร้างเองอัตโนมัติ) ----------
db = sqlite3.connect("library.db")
db.row_factory = sqlite3.Row
db.executescript(
    """
    CREATE TABLE IF NOT EXISTS titles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        name_key TEXT NOT NULL,
        kind TEXT NOT NULL,
        first_by INTEGER NOT NULL,
        UNIQUE(name_key, kind)
    );
    CREATE TABLE IF NOT EXISTS ratings (
        title_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        stars INTEGER NOT NULL,
        review TEXT,
        PRIMARY KEY (title_id, user_id)
    );
    """
)
db.commit()


# ---------- ตัวบอท ----------
class LibraryBot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        if GUILD:
            # ลงทะเบียนในเซิร์ฟทดสอบ (ขึ้นทันที)
            self.tree.copy_global_to(guild=GUILD)
            await self.tree.sync(guild=GUILD)
        else:
            await self.tree.sync()


bot = LibraryBot()


@bot.event
async def on_ready():
    print(f"ออนไลน์แล้ว: {bot.user}")


def is_admin(interaction: discord.Interaction) -> bool:
    perms = getattr(interaction.user, "guild_permissions", None)
    return bool(perms and perms.administrator)


kind_choices = [app_commands.Choice(name=k, value=k) for k in KINDS]


# ---------- /สวัสดี ----------
@bot.tree.command(name="สวัสดี", description="ทดสอบว่าบอทตอบได้ไหม")
async def hello(interaction: discord.Interaction):
    await interaction.response.send_message("สวัสดีค่ะ บรรณารักษ์ประจำเซิร์ฟพร้อมทำงานแล้ว 📚")


# ---------- /แนะนำเรื่อง (ทุกคนใช้ได้) ----------
@bot.tree.command(name="แนะนำเรื่อง", description="แนะนำอนิเมะ/หนัง/ซีรีส์ พร้อมให้ดาว")
@app_commands.describe(
    name="ชื่อเรื่อง",
    kind="ประเภท",
    stars="ให้กี่ดาว (1-5)",
    review="รีวิวสั้นๆ (ไม่บังคับ)",
)
@app_commands.rename(name="ชื่อเรื่อง", kind="ประเภท", stars="ดาว", review="รีวิว")
@app_commands.choices(kind=kind_choices)
async def recommend(
    interaction: discord.Interaction,
    name: app_commands.Range[str, 1, 100],
    kind: app_commands.Choice[str],
    stars: app_commands.Range[int, 1, 5],
    review: app_commands.Range[str, 1, 200] | None = None,
):
    name = name.strip()
    key = name.casefold()

    row = db.execute(
        "SELECT id FROM titles WHERE name_key=? AND kind=?", (key, kind.value)
    ).fetchone()
    is_new = row is None
    if is_new:
        cur = db.execute(
            "INSERT INTO titles (name, name_key, kind, first_by) VALUES (?,?,?,?)",
            (name, key, kind.value, interaction.user.id),
        )
        title_id = cur.lastrowid
    else:
        title_id = row["id"]

    # คนละ 1 โหวตต่อเรื่อง ให้ซ้ำคือแก้ของเดิม
    db.execute(
        """INSERT INTO ratings (title_id, user_id, stars, review) VALUES (?,?,?,?)
           ON CONFLICT(title_id, user_id) DO UPDATE SET stars=excluded.stars, review=excluded.review""",
        (title_id, interaction.user.id, stars, review),
    )
    db.commit()

    stat = db.execute(
        "SELECT AVG(stars) AS avg, COUNT(*) AS n FROM ratings WHERE title_id=?", (title_id,)
    ).fetchone()

    embed = discord.Embed(
        title=f"{name}",
        description=f"**{kind.value}** • แนะนำโดย {interaction.user.mention}",
        color=0xF4A6C0,
    )
    embed.add_field(name="ดาวจากผู้แนะนำ", value="⭐" * stars, inline=True)
    embed.add_field(
        name="คะแนนรวมของเซิร์ฟ", value=f"{stat['avg']:.1f} / 5 ({stat['n']} คน)", inline=True
    )
    if review:
        embed.add_field(name="รีวิว", value=review, inline=False)
    embed.set_footer(text="เรื่องใหม่ในคลัง!" if is_new else "รวมเข้ากับเรื่องที่มีอยู่แล้ว")
    await interaction.response.send_message(embed=embed)


# ---------- /อันดับ (ทุกคนใช้ได้) ----------
@bot.tree.command(name="อันดับ", description="ดู Top 10 เรื่องคะแนนสูงสุดของเซิร์ฟ")
@app_commands.describe(kind="เลือกประเภท (ไม่เลือก = ทุกประเภท)")
@app_commands.rename(kind="ประเภท")
@app_commands.choices(kind=kind_choices)
async def ranking(interaction: discord.Interaction, kind: app_commands.Choice[str] | None = None):
    sql = """SELECT t.name, t.kind, AVG(r.stars) AS avg, COUNT(*) AS n
             FROM titles t JOIN ratings r ON r.title_id = t.id"""
    params = []
    if kind:
        sql += " WHERE t.kind = ?"
        params.append(kind.value)
    sql += " GROUP BY t.id ORDER BY avg DESC, n DESC LIMIT 10"
    rows = db.execute(sql, params).fetchall()

    if not rows:
        await interaction.response.send_message("ยังไม่มีเรื่องในคลังเลยค่ะ ลองใช้ `/แนะนำเรื่อง` เป็นคนแรกดู 🌸")
        return

    lines = [
        f"**{i}.** {r['name']} ({r['kind']}) — ⭐ {r['avg']:.1f} จาก {r['n']} คน"
        for i, r in enumerate(rows, start=1)
    ]
    title = f"🏆 Top 10 {kind.value}ของชาวเซิร์ฟ" if kind else "🏆 Top 10 ของชาวเซิร์ฟ"
    await interaction.response.send_message(
        embed=discord.Embed(title=title, description="\n".join(lines), color=0xF4A6C0)
    )


# ---------- /ลบเรื่อง (แอดมินเท่านั้น) ----------
@bot.tree.command(name="ลบเรื่อง", description="[แอดมิน] ลบเรื่องออกจากคลัง")
@app_commands.describe(name="ชื่อเรื่องที่จะลบ", kind="ประเภท")
@app_commands.rename(name="ชื่อเรื่อง", kind="ประเภท")
@app_commands.choices(kind=kind_choices)
@app_commands.default_permissions(administrator=True)  # ซ่อนจากคนที่ไม่ใช่แอดมิน
@app_commands.guild_only()
async def delete_title(interaction: discord.Interaction, name: str, kind: app_commands.Choice[str]):
    # เช็กสิทธิ์ซ้ำในโค้ดอีกชั้น
    if not is_admin(interaction):
        await interaction.response.send_message("คำสั่งนี้สำหรับแอดมินเท่านั้นค่ะ", ephemeral=True)
        return

    row = db.execute(
        "SELECT id FROM titles WHERE name_key=? AND kind=?", (name.strip().casefold(), kind.value)
    ).fetchone()
    if not row:
        await interaction.response.send_message("ไม่พบเรื่องนี้ในคลังค่ะ", ephemeral=True)
        return

    db.execute("DELETE FROM ratings WHERE title_id=?", (row["id"],))
    db.execute("DELETE FROM titles WHERE id=?", (row["id"],))
    db.commit()
    await interaction.response.send_message(f"ลบ **{name}** ออกจากคลังแล้วค่ะ", ephemeral=True)


bot.run(TOKEN)

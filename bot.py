import os
import discord
from discord.ext import commands, tasks
from discord import app_commands
from dotenv import load_dotenv
from datetime import date, datetime, timedelta
import db

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

# (선택) 개발 중엔 길드 싱크를 강력 권장
# .env에 GUILD_ID=123456789012345678 넣어두면 즉시 반영됨
GUILD_ID = int(os.getenv("GUILD_ID", "0"))

ATTEND_CHANNEL_NAME = "출석체크"
PROBLEM_CHANNEL_NAME = "문제공지"  # 문제 공지 채널 이름

intents = discord.Intents.default()
intents.members = True  # auto_absent에서 필요
# message_content는 슬래시만 쓸거면 없어도 됨. (prefix !sync 제거했으니)
# intents.message_content = True

class AlgoBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        # ✅ 개발 단계: 길드 싱크로 즉시 반영
        if GUILD_ID:
            guild_obj = discord.Object(id=GUILD_ID)
            await self.tree.sync(guild=guild_obj)
            print(f"✅ Guild Sync 완료 (GUILD_ID={GUILD_ID})")
        else:
            # 운영 단계: 전역 sync (반영이 느릴 수 있음)
            await self.tree.sync()
            print("✅ Global Sync 완료")

        auto_absent.start()
        daily_problem_announcement.start()

bot = AlgoBot()

@bot.event
async def on_ready():
    db.init_db()
    print(f"🤖 봇 로그인 완료: {bot.user}")
    print(f"📦 로드된 슬래시 명령어: {[cmd.name for cmd in bot.tree.get_commands()]}")

    # 멤버 캐시가 비어있으면 auto_absent가 못 돌 수 있으니 chunk 시도
    for g in bot.guilds:
        try:
            await g.chunk(cache=True)
        except Exception:
            pass

def is_weekday():
    return date.today().weekday() <= 4  # 월~금

# =========================
# 슬래시 명령 에러 핸들러 (이거 없으면 "출석만 되는 것처럼" 보이기 쉬움)
# =========================
@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    print("❌ AppCommandError:", repr(error))

    if isinstance(error, app_commands.MissingPermissions):
        msg = "❌ 권한이 없습니다."
    else:
        msg = f"❌ 오류 발생: {type(error).__name__}"

    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)

# =========================
# /sync (개발용) : 길드 싱크 즉시 반영
# =========================
@bot.tree.command(name="sync", description="(개발용) 이 서버에 슬래시 명령을 동기화합니다")
@app_commands.checks.has_permissions(administrator=True)
async def sync_slash(interaction: discord.Interaction):
    guild_obj = discord.Object(id=interaction.guild.id)
    synced = await bot.tree.sync(guild=guild_obj)
    await interaction.response.send_message(f"✅ 이 서버에 {len(synced)}개 명령 동기화 완료", ephemeral=True)

# =========================
# /출석
# =========================
@bot.tree.command(name="출석", description="오늘 출석합니다")
async def attend(interaction: discord.Interaction):
    if interaction.channel.name != ATTEND_CHANNEL_NAME:
        await interaction.response.send_message("❌ 출석은 #출석체크 채널에서만 가능합니다.", ephemeral=True)
        return

    if not is_weekday():
        await interaction.response.send_message("📅 오늘은 출석 대상 요일이 아닙니다.", ephemeral=True)
        return

    success = db.record_attendance(interaction.user.id, "출석")
    if not success:
        await interaction.response.send_message("이미 오늘 출석 또는 결석 처리되었습니다.", ephemeral=True)
        return

    await interaction.response.send_message(f"{interaction.user.mention} ✅ 출석 완료")

# =========================
# /결석사유
# =========================
@bot.tree.command(name="결석사유", description="오늘 결석 사유를 제출합니다")
@app_commands.describe(reason="결석 사유를 입력하세요")
async def absent_reason(interaction: discord.Interaction, reason: str):
    if not is_weekday():
        await interaction.response.send_message("📅 오늘은 출석 대상 요일이 아닙니다.", ephemeral=True)
        return

    success = db.record_attendance(interaction.user.id, "결석", reason)
    if not success:
        await interaction.response.send_message("이미 오늘 출석 또는 결석 처리되었습니다.", ephemeral=True)
        return

    await interaction.response.send_message(f"📌 결석 처리 완료\n사유: {reason}")

# =========================
# /월정산 (관리자 전용)
# =========================
@bot.tree.command(name="월정산", description="이번 달 벌금 정산")
@app_commands.checks.has_permissions(administrator=True)
async def monthly_summary(interaction: discord.Interaction):
    results = db.get_monthly_fine()
    if not results:
        await interaction.response.send_message("이번 달 벌금 내역이 없습니다.")
        return

    msg = "📊 이번 달 벌금 정산\n\n"
    for user_id, absent, total in results:
        user = await bot.fetch_user(user_id)
        msg += f"{user.name} : 결석 {absent}회 / {total}원\n"
    await interaction.response.send_message(msg)

# =========================
# /스터디가입
# =========================
@bot.tree.command(name="스터디가입", description="스터디 멤버로 등록합니다 (알림 및 랭킹 참여)")
async def register_study(interaction: discord.Interaction):
    success = db.register_member(interaction.user.id)
    if success:
        await interaction.response.send_message(f"🎉 {interaction.user.mention}님, 스터디 멤버로 등록되었습니다!")
    else:
        await interaction.response.send_message("이미 등록된 멤버입니다.", ephemeral=True)

# =========================
# /문제등록
# =========================
@bot.tree.command(name="문제등록", description="다음 날 풀 2문제를 등록합니다 (URL 입력)")
@app_commands.describe(url1="첫 번째 문제 URL", url2="두 번째 문제 URL")
async def register_daily_problem(interaction: discord.Interaction, url1: str, url2: str):
    tomorrow = date.today() + timedelta(days=1)
    tomorrow_str = str(tomorrow)

    success1, msg1 = db.register_problem_v2(url1, interaction.user.id, tomorrow_str)
    if not success1:
        await interaction.response.send_message(f"❌ 1번 문제 등록 실패: {msg1}", ephemeral=True)
        return

    success2, msg2 = db.register_problem_v2(url2, interaction.user.id, tomorrow_str)
    if not success2:
        await interaction.response.send_message(
            f"⚠️ 1번 문제는 등록되었으나, 2번 문제 등록 실패: {msg2}\n다른 문제를 등록해주세요.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        f"✅ {tomorrow_str}일자 문제 등록 완료!\n1. {url1}\n2. {url2}"
    )

# =========================
# /문제해결
# =========================
@bot.tree.command(name="문제해결", description="문제를 해결하고 포인트를 받으세요 (문제 ID 또는 URL)")
@app_commands.describe(problem_identifier="해결한 문제의 ID (숫자) 또는 URL")
async def solve_question(interaction: discord.Interaction, problem_identifier: str):
    success, msg = db.solve_problem(interaction.user.id, problem_identifier)
    if success:
        await interaction.response.send_message(f"🎉 {interaction.user.mention} {msg}")
    else:
        await interaction.response.send_message(f"❌ {msg}", ephemeral=True)

# =========================
# /랭킹
# =========================
@bot.tree.command(name="랭킹", description="현재 스터디 랭킹을 확인합니다")
async def show_ranking(interaction: discord.Interaction):
    ranking = db.get_ranking()
    if not ranking:
        await interaction.response.send_message("아직 랭킹 데이터가 없습니다.")
        return

    embed = discord.Embed(title="🏆 스터디 랭킹", color=0xFFD700)
    for idx, (user_id, points, count) in enumerate(ranking, 1):
        try:
            user = await bot.fetch_user(user_id)
            name = user.display_name
        except Exception:
            name = "Unknown"

        embed.add_field(
            name=f"{idx}위. {name}",
            value=f"💎 {points}점 ({count}문제 해결)",
            inline=False
        )
    await interaction.response.send_message(embed=embed)


# =========================
# /출제자 (라운드 로빈 예측 적용)
# =========================
@bot.tree.command(name="출제자", description="오늘과 내일의 문제 출제자를 확인합니다")
async def show_proposer(interaction: discord.Interaction):
    members = db.get_all_members()
    if not members:
        await interaction.response.send_message("❌ 등록된 스터디 멤버가 없습니다.", ephemeral=True)
        return

    today = date.today()
    tomorrow = today + timedelta(days=1)
    
    # DB에서 실제 등록된 정보 가져오기
    today_active = db.get_problems_by_date(str(today))
    tomorrow_active = db.get_problems_by_date(str(tomorrow))

    # --- 라운드 로빈 예측 로직 ---
    def predict_user(target_date):
        # 1. 마지막으로 출제된 기록 찾기
        last_info = db.get_last_problem_info()
        
        if not last_info:
            # 기록이 아예 없으면 첫 번째 멤버부터 시작한다고 가정
            return members[0]
        
        last_date_str, last_proposer_id = last_info
        last_date = datetime.strptime(last_date_str, "%Y-%m-%d").date()
        
        # 마지막 출제자가 현재 멤버 리스트의 몇 번째인지 찾기
        try:
            current_idx = members.index(last_proposer_id)
        except ValueError:
            current_idx = 0 # 멤버가 나갔으면 0번부터
            
        # last_date에서 target_date까지 '평일'이 며칠 지났는지 계산
        days_diff = 0
        curr = last_date
        while curr < target_date:
            curr += timedelta(days=1)
            # 월~금(0~4)이면 카운트
            if curr.weekday() <= 4:
                days_diff += 1
        
        if curr > target_date: 
            # target_date가 last_date보다 과거인 경우 (거의 없겠지만)
            return None 

        next_idx = (current_idx + days_diff) % len(members)
        return members[next_idx]

    # 오늘/내일 예상 출제자 계산
    today_expected_uid = predict_user(today)
    tomorrow_expected_uid = predict_user(tomorrow)
    
    # User 객체 Fetch 함수
    async def get_name(uid):
        if uid is None: return "정보 없음"
        try:
            u = await bot.fetch_user(uid)
            return u.mention
        except:
            return f"알 수 없음({uid})"

    embed = discord.Embed(title="📅 문제 출제 순서 (라운드 로빈)", color=0x3498db)
    
    # 1. 오늘
    today_names = []
    # 실제 등록된 사람 표시
    if today_active:
        proposers = {pid for _, _, pid in today_active}
        for pid in proposers:
            today_names.append(f"{await get_name(pid)} (제출완료)")
    else:
        # 등록 안됐으면 예상자 표시
        if today.weekday() > 4:
             today_names.append("주말 (출제 없음)")
        else:
             today_names.append(f"{await get_name(today_expected_uid)} (예정)")

    embed.add_field(name=f"오늘 ({today})", value=", ".join(today_names), inline=False)

    # 2. 내일
    tomorrow_names = []
    if tomorrow_active:
        proposers = {pid for _, _, pid in tomorrow_active}
        for pid in proposers:
            tomorrow_names.append(f"{await get_name(pid)} (제출완료)")
    else:
        if tomorrow.weekday() > 4:
            tomorrow_names.append("주말 (출제 없음)")
        else:
            tomorrow_names.append(f"{await get_name(tomorrow_expected_uid)} (예정)")

    embed.add_field(name=f"내일 ({tomorrow})", value=", ".join(tomorrow_names), inline=False)
    
    await interaction.response.send_message(embed=embed)


# =========================
# 자동 결석 처리 (23:59)
# =========================
@tasks.loop(minutes=1)
async def auto_absent():
    now = datetime.now()
    if now.hour != 23 or now.minute != 59:
        return
    if not is_weekday():
        return

    for guild in bot.guilds:
        # members intent가 꺼져있으면 members가 비어있을 수 있음
        for member in getattr(guild, "members", []):
            if member.bot:
                continue

            absent_marked = db.mark_absent_if_missing(member.id)
            if absent_marked:
                try:
                    await member.send(
                        "📌 오늘 출석 기록이 없어 **자동 결석 처리**되었습니다.\n"
                        "결석 1회 = 3,000원이 부과되었습니다."
                    )
                except discord.Forbidden:
                    pass

# =========================
# 일일 문제 공지 (23:00)
# =========================
@tasks.loop(minutes=1)
async def daily_problem_announcement():
    now = datetime.now()
    if now.hour != 23 or now.minute != 0:
        return

    weekday = now.weekday()  # 0=월 ... 6=일
    if weekday == 4 or weekday == 5:  # 금, 토는 스킵 (요구사항 그대로)
        return

    target_date = now.date() + timedelta(days=1)
    target_date_str = str(target_date)

    problems = db.get_problems_by_date(target_date_str)

    for guild in bot.guilds:
        channel = discord.utils.get(guild.text_channels, name=PROBLEM_CHANNEL_NAME)
        if not channel:
            print(f"⚠️ [{guild.name}] '{PROBLEM_CHANNEL_NAME}' 채널을 찾을 수 없습니다.")
            continue

        if not problems:
            await channel.send(f"📢 {target_date_str}일자 문제가 등록되지 않았습니다! 😭")
            continue

        embed = discord.Embed(
            title=f"📅 {target_date_str} 오늘의 알고리즘",
            description="오늘 22:00까지 제출해주세요!",
            color=0x00ff00
        )

        for pid, url, proposer_id in problems:
            try:
                proposer = await bot.fetch_user(proposer_id)
                proposer_name = proposer.display_name
            except Exception:
                proposer_name = "알 수 없음"

            embed.add_field(
                name=f"문제 ID: {pid}",
                value=f"[문제 보러가기]({url})\n출제자: {proposer_name}",
                inline=False
            )

        members = db.get_all_members()
        mentions = " ".join([f"<@{uid}>" for uid in members]) if members else ""
        await channel.send(content=mentions, embed=embed)

bot.run(TOKEN)

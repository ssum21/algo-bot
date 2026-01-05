import sqlite3
from datetime import date, datetime

DB_PATH = "study.db"

conn = sqlite3.connect(DB_PATH, check_same_thread=False)
cur = conn.cursor()

def init_db():
    cur.execute("""
    CREATE TABLE IF NOT EXISTS attendance (
        user_id INTEGER,
        day TEXT,
        status TEXT,
        reason TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS fine (
        user_id INTEGER PRIMARY KEY,
        absent INTEGER DEFAULT 0,
        total INTEGER DEFAULT 0
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS study_members (
        user_id INTEGER PRIMARY KEY,
        joined_at TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        points INTEGER DEFAULT 0,
        solved_count INTEGER DEFAULT 0
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS problems_v2 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        url TEXT UNIQUE,
        target_date TEXT,
        proposer_id INTEGER,
        created_at TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS solves (
        user_id INTEGER,
        problem_id INTEGER,
        solved_at TEXT,
        UNIQUE(user_id, problem_id)
    )
    """)

    conn.commit()

# =========================
# 출석/벌금
# =========================
def already_checked(user_id, day):
    cur.execute("SELECT 1 FROM attendance WHERE user_id=? AND day=?", (user_id, day))
    return cur.fetchone() is not None

def record_attendance(user_id, status, reason=None):
    today = str(date.today())
    if already_checked(user_id, today):
        return False

    cur.execute("INSERT INTO attendance VALUES (?, ?, ?, ?)", (user_id, today, status, reason))

    if status == "결석":
        cur.execute("INSERT OR IGNORE INTO fine(user_id) VALUES (?)", (user_id,))
        cur.execute("UPDATE fine SET absent = absent + 1, total = total + 3000 WHERE user_id=?", (user_id,))

    conn.commit()
    return True

def mark_absent_if_missing(user_id):
    today = str(date.today())
    if already_checked(user_id, today):
        return False

    cur.execute("INSERT INTO attendance VALUES (?, ?, ?, ?)", (user_id, today, "결석", "자동 결석 처리"))
    cur.execute("INSERT OR IGNORE INTO fine(user_id) VALUES (?)", (user_id,))
    cur.execute("UPDATE fine SET absent = absent + 1, total = total + 3000 WHERE user_id=?", (user_id,))
    conn.commit()
    return True

def get_monthly_fine():
    cur.execute("SELECT user_id, absent, total FROM fine")
    return cur.fetchall()

# =========================
# 스터디원
# =========================
def register_member(user_id):
    try:
        cur.execute("INSERT INTO study_members (user_id, joined_at) VALUES (?, ?)", (user_id, str(datetime.now())))
        cur.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (user_id,))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False

def get_all_members():
    # 가입 순서(rowid or joined_at)대로 정렬하여 반환
    cur.execute("SELECT user_id FROM study_members ORDER BY joined_at ASC, rowid ASC")
    return [row[0] for row in cur.fetchall()]

def get_last_problem_info():
    """
    가장 마지막으로 등록된 문제의 (날짜, 출제자ID)를 반환.
    없으면 None 반환.
    """
    cur.execute("SELECT target_date, proposer_id FROM problems_v2 ORDER BY target_date DESC LIMIT 1")
    return cur.fetchone()


# =========================
# 문제
# =========================
def get_problems_by_date(target_date_str):
    cur.execute("SELECT id, url, proposer_id FROM problems_v2 WHERE target_date=?", (target_date_str,))
    return cur.fetchall()

def is_url_registered(url):
    cur.execute("SELECT 1 FROM problems_v2 WHERE url=?", (url,))
    return cur.fetchone() is not None

def register_problem_v2(url, proposer_id, target_date_str):
    if is_url_registered(url):
        return False, "이미 등록된 적 있는 문제입니다."

    cur.execute("SELECT COUNT(*) FROM problems_v2 WHERE target_date=?", (target_date_str,))
    count = cur.fetchone()[0]
    if count >= 2:
        return False, f"{target_date_str}일자 문제는 이미 2개가 모두 등록되었습니다."

    cur.execute(
        "INSERT INTO problems_v2 (url, target_date, proposer_id, created_at) VALUES (?, ?, ?, ?)",
        (url, target_date_str, proposer_id, str(datetime.now()))
    )
    conn.commit()
    return True, "등록 성공"

# =========================
# 해결/랭킹
# =========================

def solve_problem(user_id, problem_id_or_url):
    # 입력이 숫자인지, URL인지 판별하여 처리
    # 1. 숫자면 ID로 간주
    if str(problem_id_or_url).isdigit():
        problem_id = int(problem_id_or_url)
        cur.execute("SELECT 1 FROM problems_v2 WHERE id=?", (problem_id,))
    else:
        # 2. 문자열이면 URL로 간주 (정확히 일치하는지 확인)
        cur.execute("SELECT id FROM problems_v2 WHERE url=?", (problem_id_or_url,))
        row = cur.fetchone()
        if row:
            problem_id = row[0]
        else:
            return False, "존재하지 않는 문제 ID 또는 URL입니다."

    # 문제 존재 여부는 위에서 확인됨 (URL case), ID case는 재확인 필요
    if str(problem_id_or_url).isdigit():
        if cur.fetchone() is None:
            return False, "존재하지 않는 문제 ID입니다."

    try:
        cur.execute(
            "INSERT INTO solves (user_id, problem_id, solved_at) VALUES (?, ?, ?)",
            (user_id, problem_id, str(datetime.now()))
        )
    except sqlite3.IntegrityError:
        return False, "이미 해결한 문제입니다."

    # 포인트 지급 (1문제당 10점)
    cur.execute(
        "INSERT OR IGNORE INTO users (user_id) VALUES (?)",
        (user_id,)
    )
    cur.execute(
        "UPDATE users SET points = points + 10, solved_count = solved_count + 1 WHERE user_id=?",
        (user_id,)
    )
    conn.commit()
    return True, "정답 처리 완료! (10포인트 획득)"

def get_ranking():
    cur.execute("SELECT user_id, points, solved_count FROM users ORDER BY points DESC LIMIT 10")
    return cur.fetchall()

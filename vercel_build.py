"""Vercel build bosqichi: sozlamalarni tekshiradi va bazani yangilaydi."""
import os
import subprocess
import sys

REQUIRED = ("DATABASE_URL",)
LIVE = ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")

missing = [name for name in REQUIRED if not os.environ.get(name)]
if missing:
    sys.exit(f"XATO: Vercel → Settings → Environment Variables bo'limida yo'q: {', '.join(missing)}. README'dagi «Vercel» bo'limiga qarang.")
if not all(os.environ.get(name) for name in LIVE):
    print("OGOHLANTIRISH: LIVEKIT_ qiymatlari to'liq emas, jonli dars ishlamaydi.")

# Migratsiya uchun Neon’ning to‘g‘ridan-to‘g‘ri (pooler’siz) manzili ishonchliroq.
env = {**os.environ, "DATABASE_URL": os.environ.get("DATABASE_URL_UNPOOLED") or os.environ["DATABASE_URL"]}
subprocess.run([sys.executable, "manage.py", "migrate", "--noinput"], check=True, env=env)
subprocess.run([sys.executable, "manage.py", "collectstatic", "--noinput"], check=True, env=env)
# LiveKit manzili va kalitlari haqiqatan ishlashini ko‘rsatadi. Xato bo‘lsa ham sayt chiqadi, faqat jonli dars ishlamaydi.
if subprocess.run([sys.executable, "manage.py", "check_recordings"], env=env).returncode:
    print("OGOHLANTIRISH: yozuvlar xotirasi ishlamadi, darslar yozib olinmaydi.")
if subprocess.run([sys.executable, "manage.py", "check_livekit"], env=env).returncode:
    print("OGOHLANTIRISH: LiveKit ulanmadi, LIVEKIT_ qiymatlarini tekshiring.")

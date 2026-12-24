import os

PROJE_KLASORU = os.path.dirname(os.path.abspath(__file__))
CIKTI_KLASORU = os.path.join(PROJE_KLASORU, "output")
BELGE_KLASORU = os.path.join(CIKTI_KLASORU, "docs")
README_YOLU = os.path.join(CIKTI_KLASORU, "README.md")
KALITE_RAPORU = os.path.join(CIKTI_KLASORU, "kalite_raporu.txt")
GECMIS_DOSYASI = os.path.join(PROJE_KLASORU, "logs", "islem_gecmisi.csv")

MODEL = os.environ.get("OPENAI_MODEL", "gpt-5.6-luna")
# Yerel modeller yavaş olabildiği için saniye cinsinden değiştirilebilir
ZAMAN_ASIMI = float(os.environ.get("OPENAI_TIMEOUT", "180"))
KARAKTER_SINIRI = 20000

DILLER = {".py": "Python", ".java": "Java", ".cpp": "C++"}
HARIC_KLASORLER = {".git", ".venv", "node_modules", "output", "__pycache__"}

BASLIKLAR = [
    "Proje Açıklaması",
    "Kullanılan Teknolojiler",
    "Kurulum",
    "Kullanım",
    "Dosya Yapısı",
    "Sınıf ve Metotlar",
    "Hata ve Sınır Durumları",
    "Geliştirme Önerileri",
]

import subprocess
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
SAMPLES_DIR = ROOT / "static" / "samples"
SAMPLES_DIR.mkdir(parents=True, exist_ok=True)


def generate_sample_prescriptions():
    """Generate crisp sample prescription & medicine label PNGs for instant OCR testing."""
    try:
        font_title = ImageFont.truetype("arialbd.ttf", 28)
        font_body = ImageFont.truetype("arial.ttf", 22)
        font_small = ImageFont.truetype("arial.ttf", 18)
    except Exception:
        font_title = ImageFont.load_default()
        font_body = ImageFont.load_default()
        font_small = ImageFont.load_default()

    # Sample 1: Diabetes & BP Prescription
    img1 = Image.new("RGB", (820, 440), "#FFFFFF")
    d1 = ImageDraw.Draw(img1)
    d1.rectangle([16, 16, 804, 424], outline="#1B4965", width=3)
    d1.text((40, 36), "AROGYA CLINIC - SENIOR CARE PRESCRIPTION", fill="#1B4965", font=font_title)
    d1.text((40, 84), "Patient: Ramesh Sharma (Age 72)   Dr. Ananya Sen (MD)", fill="#333333", font=font_small)
    d1.line([40, 118, 780, 118], fill="#CCCCCC", width=2)
    lines1 = [
        "1. Tab Amlodipine 5mg - 1-0-0 (After Breakfast)",
        "2. Tab Metformin 500mg - 1-0-1 (After Food)",
        "3. Tab Atorvastatin 10mg - 0-0-1 (At Bedtime)",
        "4. Tab Pantoprazole 40mg - 1-0-0 (Before Breakfast)",
    ]
    y = 148
    for ln in lines1:
        d1.text((48, y), ln, fill="#111111", font=font_body)
        y += 58
    img1.save(SAMPLES_DIR / "prescription_diabetes_bp.png")

    # Sample 2: Medicine Label
    img2 = Image.new("RGB", (760, 320), "#F8FAFC")
    d2 = ImageDraw.Draw(img2)
    d2.rectangle([16, 16, 744, 304], outline="#0F766E", width=4)
    d2.text((40, 40), "Tab Amlodipine 5mg (BP Care)", fill="#0F766E", font=font_title)
    d2.text((40, 105), "Dosage: 1-0-0 Once Daily After Breakfast", fill="#111111", font=font_body)
    d2.text((40, 155), "Tab Dolo 650 (Paracetamol) - If Fever", fill="#111111", font=font_body)
    d2.text((40, 210), "Keep in cool dry place. Stand up slowly.", fill="#475569", font=font_small)
    img2.save(SAMPLES_DIR / "medicine_label_amlodipine.png")
    print("Generated sample prescription images in static/samples/")


def build_executable():
    generate_sample_prescriptions()
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        "ArogyaAI",
        "--add-data",
        f"{ROOT / 'templates'};templates",
        "--add-data",
        f"{ROOT / 'static'};static",
        "--hidden-import",
        "db",
        "--hidden-import",
        "ai_ocr",
        "--hidden-import",
        "config",
        str(ROOT / "app.py"),
    ]
    print("Running PyInstaller:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(ROOT))
    print("Build complete! Executable:", ROOT / "dist" / "ArogyaAI.exe")


if __name__ == "__main__":
    build_executable()

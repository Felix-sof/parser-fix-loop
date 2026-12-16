# Kayıt listesi (Windows)

## Kayıttan önce
- [ ] Bildirimler kapalı (Ayarlar > Sistem > Bildirimler > Rahatsız etme).
- [ ] Terminal tam ekran, koyu tema, yazı boyutu 18 punto veya üstü.
- [ ] Tarayıcıda PR #5 açık: https://github.com/Felix-sof/parser-fix-loop/pull/5
- [ ] Prova: `powershell -ExecutionPolicy Bypass -File demo\run_demo.ps1 -NoPause` (2 dk)
- [ ] Ekranda anahtar, e-posta veya özel sekme yok.

## Kayıt programı
- **OBS:** Ayarlar > Video: temel ve çıkış çözünürlüğü 1920x1080, 30 FPS. Kaynak: Ekran
  Yakalama ve Mikrofon. Çıkış > Kayıt biçimi: MKV (çökse de dosya kurtulur).
- **Hızlı yol:** Windows Ekran Alıntısı Aracı, kamera simgesi, mikrofon açık.

## Sahneler
1. Terminal: `powershell -ExecutionPolicy Bypass -File demo\run_demo.ps1`
2. Her adımda `SCRIPT_TR.md` içindeki bölümü oku, sonra Enter'a bas.
3. ADIM 7'de tarayıcıya, PR #5 sekmesine geç ve kapanışı oku.
4. Kaydı durdur. ADIM 2 ve 3'teki sessiz beklemeler kurguda kesilir.

Yarıda kalırsa: `uv run python demo/restore_parser.py`, sonra baştan başla.

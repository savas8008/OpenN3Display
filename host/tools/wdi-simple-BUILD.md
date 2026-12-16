# wdi-simple.exe derleme kaydı

| Alan | Değer |
|---|---|
| Dosya | `wdi-simple.exe` (PE32+, x86-64, konsol, strip edilmiş, 3 367 424 bayt) |
| SHA-256 | `6d15412aa9b525f243454d8280c679c02e7ced4e058e495946ff9a7210ba2d68` |
| Kaynak | https://github.com/pbatard/libwdi, commit `30df0c0e051b0132c4b9ebed8c054bc8eb3aaaec` (`v1.5.1-4-g30df0c0`, 17 Tem 2025) |
| Lisans | libwdi: LGPL-3.0 (statik bağlı) |
| Derleyici | Ubuntu 24.04, `x86_64-w64-mingw32-gcc` 13 (win32 thread modeli), çapraz derleme |
| Mimari | Yalnızca 64 bit (`--disable-32bit`); 32 bit Windows'ta çalışmaz |
| Gömülü sürücü dosyaları | `installer_x64.exe` (libwdi), `WdfCoInstaller01011.dll`, `winusbcoinstaller2.dll` |

## Gömülü Microsoft DLL'leri

Microsoft'un resmî WDK 8 yeniden dağıtılabilir paketinden alındı:
`https://go.microsoft.com/fwlink/p/?LinkID=253170` →
`download.microsoft.com/.../wdfcoinstaller.msi`
(SHA-256 `29314207814ce9d5d73695f7e9239539cf37c79e750b9d5ea5a5ef5487a583d6`).

| DLL (x64) | SHA-256 | İmza (Authenticode) |
|---|---|---|
| WdfCoInstaller01011.dll | `f6fb39a8578f19616570d5a3dc7212c84a9da232b30a03376bbf08f4264fedf2` | Microsoft Windows |
| winusbcoinstaller2.dll | `981a17effddbc20377512ddaec9f22c2b7067e17a3e2a8ccf82bb7bb7b2420b6` | Microsoft Windows Component Publisher |

## Yeniden üretme (Linux)

```bash
sudo apt-get install -y mingw-w64 autoconf automake libtool msitools
git clone https://github.com/pbatard/libwdi && cd libwdi
git checkout 30df0c0e051b0132c4b9ebed8c054bc8eb3aaaec
curl -L -o wdfcoinstaller.msi "https://go.microsoft.com/fwlink/p/?LinkID=253170"
mkdir msi && msiextract -C msi wdfcoinstaller.msi
mkdir -p ../wdk && cp -r "msi/Program Files/Windows Kits/8.0/redist" ../wdk/
./bootstrap.sh
./configure --host=x86_64-w64-mingw32 CC_FOR_BUILD=gcc --disable-32bit \
  --enable-examples-build --disable-debug \
  --with-wdkdir="$PWD/../wdk" --with-wdfver=1011
# Çapraz derlemede configure bu iki makroyu tanımlamıyor; elle ekle:
sed -i 's|/\* #undef COINSTALLER_DIR \*/|#define COINSTALLER_DIR "wdf"|; s|/\* #undef X64_DIR \*/|#define X64_DIR "x64"|' config.h
make -j4
x86_64-w64-mingw32-strip examples/wdi-simple.exe
```

Not: Derleme bayt bayt tekrarlanabilir (reproducible) değildir; PE zaman damgası
her derlemede değişir. Doğrulamak isteyen kişi aynı adımlarla derleyip kendi
SHA-256 değerini kullanmalıdır.

## Uygulamadaki kullanım

`DeviceController.install_mi04_winusb()` (`src/openn3display/device.py`) exe'yi
SHA-256 ile doğruladıktan sonra tek UAC istemiyle şöyle çalıştırır:

```
wdi-simple.exe --name "DJI Goggles N3 (MI_04)" --vid 0x2CA3 --pid 0x<PID> --iid 4 --type 0 --dest "%TEMP%\openn3display_winusb_XXXX"
```

- `--name` verilmezse wdi-simple sürücüyü `"Microsoft XBox Controller Type S"` adıyla kurar.
- `--dest` verilmezse dosyaları çalışma dizinindeki `usb_driver\` klasörüne açar.
- `--iid` verilince `is_composite=TRUE` olur; MI_04 için gerekli. `--type 0` = WinUSB.
- Hata kodları negatiftir (`WDI_ERROR_*`, ör. -4 = NO_DEVICE); uygulama bunları adıyla loglar.
- wdi-simple'ın manifesti `asInvoker`; asıl kurulumu yapan gömülü `installer_x64.exe` yükseltme ister.
  Uygulama yine de `runas` ile başlatır, böylece yalnızca bir UAC istemi çıkar.
- Sessiz kurulum başarısız olursa Zadig yedeğine düşülür; UAC reddedilirse düşülmez.

Exe değişirse `WDI_SIMPLE_SHA256` (`device.py`), `build_exe.ps1` içindeki
`$ExpectedWdiSha`, bu dosya ve `SHA256SUMS.txt` birlikte güncellenmelidir.

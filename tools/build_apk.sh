#!/usr/bin/env bash
# 构建并签名「水文绘后台端」手机 App（APK）
# 依赖：output/_apk_sdk 内的 JDK17 + Android SDK(build-tools 34 / platform 34)
set -e
cd "$(dirname "$0")/../output/_apk_sdk"

export JAVA_HOME="$PWD/jdk-17.0.21+9"
export PATH="$JAVA_HOME/bin:$PATH"
SDK="$PWD/sdk"
BT="$SDK/build-tools/34.0.0"
PROJ="$PWD/../_apk_project"
export PROJ
OUT="$PWD/../../dist/水文绘后台端.apk"

rm -rf classes dexout res.zip base.apk unsigned.apk aligned.apk
mkdir -p classes dexout

echo "[1/6] 编译资源"
"$BT/aapt2.exe" compile --dir "$PROJ/res" -o res.zip

echo "[2/6] 链接资源（minSdk 21 / targetSdk 34）"
"$BT/aapt2.exe" link -o base.apk \
  -I "$SDK/platforms/android-34/android.jar" \
  --manifest "$PROJ/AndroidManifest.xml" \
  -R res.zip --auto-add-overlay \
  --min-sdk-version 21 --target-sdk-version 34

echo "[3/6] 编译 Java"
"$JAVA_HOME/bin/javac" -encoding UTF-8 -source 8 -target 8 \
  -classpath "$SDK/platforms/android-34/android.jar" \
  -d classes "$PROJ/java/com/shuiwenhui/admin/MainActivity.java"

echo "[4/6] 生成 dex"
"$BT/d8.bat" --release --lib "$SDK/platforms/android-34/android.jar" \
  --min-api 21 --output dexout classes/com/shuiwenhui/admin/*.class

echo "[5/6] 打包 + 对齐"
"C:/Users/82235/AppData/Local/Programs/Python/Python313/python.exe" - <<'PY'
import zipfile, shutil, os
shutil.copy('base.apk', 'unsigned.apk')
with zipfile.ZipFile('unsigned.apk', 'a', zipfile.ZIP_DEFLATED) as z:
    z.write('dexout/classes.dex', 'classes.dex')
    # 内置后台管理页面（assets/index.html）——独立 APP 的核心
    assets = os.path.join(os.environ.get('PROJ', '../_apk_project'), 'assets')
    if os.path.isdir(assets):
        for root, _dirs, files in os.walk(assets):
            for fn in files:
                fp = os.path.join(root, fn)
                arc = 'assets/' + os.path.relpath(fp, assets).replace('\\', '/')
                z.write(fp, arc)
                print('   assets:', arc)
print('   dex + assets 加入，大小', os.path.getsize('unsigned.apk'))
PY
"$BT/zipalign.exe" -f 4 unsigned.apk aligned.apk

echo "[6/6] 签名"
if [ ! -f swy.keystore ]; then
  "$JAVA_HOME/bin/keytool" -genkeypair -v -keystore swy.keystore -alias swy \
    -keyalg RSA -keysize 2048 -validity 10000 \
    -storepass shuiwenhui2026 -keypass shuiwenhui2026 \
    -dname "CN=ShuiWenHui, OU=Admin, O=ShuiWenHui, L=City, ST=State, C=CN" > keystore.log 2>&1
fi
"$BT/apksigner.bat" sign --ks swy.keystore --ks-pass pass:shuiwenhui2026 \
  --key-pass pass:shuiwenhui2026 --out "$OUT" aligned.apk
"$BT/apksigner.bat" verify "$OUT"
ls -lh "$OUT"

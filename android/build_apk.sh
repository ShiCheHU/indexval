#!/usr/bin/env bash
# =============================================================================
# 功能：
#   把 android/ 下的原生 WebView 壳应用编译为可安装的 Android APK。
#
# 做法：
#   不依赖 Gradle / Android Studio，只用 JDK 17 + Android SDK 的
#   aapt2 / d8 / zipalign / apksigner 依次编译资源、Java 并签名。
#   APK 内容：
#     - AndroidManifest.xml + res/（图标、布局、主题）
#     - com.indexval.app.MainActivity（WebView 页面 + GitHub Actions 触发）
#
# 用法：
#   ./android/build_apk.sh
#
# 前置条件：
#   - JDK 17+：JAVA_HOME，或默认路径
#       ~/Library/Java/JavaVirtualMachines/temurin-17.jdk/Contents/Home
#       /opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home
#   - Android SDK：ANDROID_HOME / ANDROID_SDK_ROOT，或 ~/Library/Android/sdk
#       需要 platforms;android-34 与 build-tools;34.0.0
#       （有 sdkmanager 时脚本会自动安装缺失组件）
#   - 首次运行会在 ~/.android-keys/ 生成签名密钥与随机密码（不进入仓库）；
#     也可用环境变量 INDEXVAL_KEYSTORE_DIR / INDEXVAL_KEYSTORE_PASS 指定。
#
# 产物：
#   - android/indexval.apk —— 同步一份供 GitHub Actions 发布到 Pages 下载
#   - dist/indexval.apk    —— 本机安装用（dist/ 不进 git）
# =============================================================================

set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$APP_DIR/.." && pwd)"
BUILD_DIR="$APP_DIR/build"
OUT_APK="$APP_DIR/indexval.apk"
DIST_DIR="$PROJECT_DIR/dist"

VERSION_NAME="1.0.0"
VERSION_CODE=1
MIN_SDK=26
TARGET_SDK=34
BUILD_TOOLS_VERSION="34.0.0"
PLATFORM_VERSION="android-34"

say() {
  printf '\n\033[1;34m==> %s\033[0m\n' "$*"
}

die() {
  printf '\n\033[1;31m错误：%s\033[0m\n' "$*" >&2
  exit 1
}

# ---------- 1. 定位 JDK ----------
if [ -z "${JAVA_HOME:-}" ] || [ ! -x "${JAVA_HOME:-}/bin/javac" ]; then
  JAVA_HOME=""
  for candidate in \
    "$HOME/Library/Java/JavaVirtualMachines/temurin-17.jdk/Contents/Home" \
    "/Library/Java/JavaVirtualMachines/temurin-17.jdk/Contents/Home" \
    "/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home" \
    "/usr/lib/jvm/java-17-openjdk-amd64" \
    "/usr/lib/jvm/java-17-openjdk"; do
    if [ -x "$candidate/bin/javac" ]; then
      JAVA_HOME="$candidate"
      break
    fi
  done
fi
[ -n "$JAVA_HOME" ] && [ -x "$JAVA_HOME/bin/javac" ] || die \
  "找不到 JDK 17。请安装 Temurin 17 到 ~/Library/Java/JavaVirtualMachines/temurin-17.jdk，或设置 JAVA_HOME。"
export JAVA_HOME
export PATH="$JAVA_HOME/bin:$PATH"

# ---------- 2. 定位 Android SDK ----------
SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
BUILD_TOOLS="$SDK/build-tools/$BUILD_TOOLS_VERSION"
ANDROID_JAR="$SDK/platforms/$PLATFORM_VERSION/android.jar"

if [ ! -x "$BUILD_TOOLS/aapt2" ] || [ ! -f "$ANDROID_JAR" ]; then
  SDKMANAGER="$SDK/cmdline-tools/latest/bin/sdkmanager"
  if [ -x "$SDKMANAGER" ]; then
    say "安装缺失的 Android SDK 组件（$PLATFORM_VERSION + build-tools $BUILD_TOOLS_VERSION）"
    yes | "$SDKMANAGER" --sdk_root="$SDK" --licenses >/dev/null 2>&1 || true
    "$SDKMANAGER" --sdk_root="$SDK" "platforms;$PLATFORM_VERSION" "build-tools;$BUILD_TOOLS_VERSION"
  else
    die "找不到 Android SDK（$SDK）。请安装 cmdline-tools 并运行：
  sdkmanager --sdk_root=\$HOME/Library/Android/sdk \"platforms;$PLATFORM_VERSION\" \"build-tools;$BUILD_TOOLS_VERSION\"
或设置 ANDROID_HOME。"
  fi
fi

AAPT2="$BUILD_TOOLS/aapt2"
D8="$BUILD_TOOLS/d8"
ZIPALIGN="$BUILD_TOOLS/zipalign"
APKSIGNER="$BUILD_TOOLS/apksigner"
KEYTOOL="$JAVA_HOME/bin/keytool"
JAVAC="$JAVA_HOME/bin/javac"
[ -x "$AAPT2" ] && [ -x "$D8" ] && [ -x "$ZIPALIGN" ] && [ -x "$APKSIGNER" ] && [ -x "$JAVAC" ] \
  || die "JDK / Android Build-Tools 不完整（$BUILD_TOOLS）"

# ---------- 3. 编译资源 ----------
say "编译资源（aapt2）"
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR/gen" "$BUILD_DIR/classes" "$BUILD_DIR/dex"

"$AAPT2" compile --dir "$APP_DIR/res" -o "$BUILD_DIR/res.zip"
"$AAPT2" link \
  -o "$BUILD_DIR/base.apk" \
  -I "$ANDROID_JAR" \
  --manifest "$APP_DIR/AndroidManifest.xml" \
  -R "$BUILD_DIR/res.zip" \
  --java "$BUILD_DIR/gen" \
  --min-sdk-version "$MIN_SDK" \
  --target-sdk-version "$TARGET_SDK" \
  --version-code "$VERSION_CODE" \
  --version-name "$VERSION_NAME" \
  --auto-add-overlay

# ---------- 4. 编译 Java ----------
say "编译 Java（javac）"
# 项目路径可能含空格，用数组逐个传文件，避免 javac @argfile / 单词拆分问题
SOURCES=()
while IFS= read -r file; do
  SOURCES+=("$file")
done < <(find "$APP_DIR/src" "$BUILD_DIR/gen" -name '*.java')
# 用 -classpath（而不是 -bootclasspath）让 javac 用 JDK 的 java.* 核心类，
# android.jar 只提供 android.* 的编译桩；D8 再用 android.jar 做脱糖。
"$JAVAC" -encoding UTF-8 -source 8 -target 8 -Xlint:-options \
  -classpath "$ANDROID_JAR" \
  -d "$BUILD_DIR/classes" \
  "${SOURCES[@]}"

# ---------- 5. dex + 打包 ----------
say "生成 classes.dex（d8）"
CLASSES=()
while IFS= read -r file; do
  CLASSES+=("$file")
done < <(find "$BUILD_DIR/classes" -name '*.class')
"$D8" --release --lib "$ANDROID_JAR" --min-api "$MIN_SDK" \
  --output "$BUILD_DIR/dex" "${CLASSES[@]}"

cp "$BUILD_DIR/base.apk" "$BUILD_DIR/unsigned.apk"
( cd "$BUILD_DIR/dex" && zip -q -j "$BUILD_DIR/unsigned.apk" classes.dex )

# ---------- 6. 对齐 + 签名 ----------
say "对齐并签名（zipalign + apksigner）"
"$ZIPALIGN" -f -p 4 "$BUILD_DIR/unsigned.apk" "$BUILD_DIR/aligned.apk"

KEYSTORE_DIR="${INDEXVAL_KEYSTORE_DIR:-$HOME/.android-keys}"
KEYSTORE="$KEYSTORE_DIR/indexval-release.jks"
PASS_FILE="$KEYSTORE_DIR/password.txt"
mkdir -p "$KEYSTORE_DIR"
chmod 700 "$KEYSTORE_DIR" 2>/dev/null || true

if [ -n "${INDEXVAL_KEYSTORE_PASS:-}" ]; then
  KS_PASS="$INDEXVAL_KEYSTORE_PASS"
elif [ -f "$PASS_FILE" ]; then
  KS_PASS="$(cat "$PASS_FILE")"
else
  KS_PASS="$(openssl rand -hex 16)"
  printf '%s' "$KS_PASS" > "$PASS_FILE"
  chmod 600 "$PASS_FILE"
fi

if [ ! -f "$KEYSTORE" ]; then
  say "首次运行：生成签名密钥 $KEYSTORE"
  "$KEYTOOL" -genkeypair \
    -keystore "$KEYSTORE" \
    -alias indexval \
    -keyalg RSA -keysize 2048 -validity 10000 \
    -storepass "$KS_PASS" -keypass "$KS_PASS" \
    -dname "CN=IndexVal, OU=Personal, O=IndexVal, C=CN" >/dev/null
  chmod 600 "$KEYSTORE"
fi
# 如果密钥已存在但密码文件丢失，提示手动指定密码
if ! "$KEYTOOL" -list -keystore "$KEYSTORE" -storepass "$KS_PASS" -alias indexval >/dev/null 2>&1; then
  die "无法用当前密码打开签名密钥 $KEYSTORE；请设置 INDEXVAL_KEYSTORE_PASS 或删除后重建。"
fi

export KS_PASS
"$APKSIGNER" sign \
  --ks "$KEYSTORE" \
  --ks-key-alias indexval \
  --ks-pass env:KS_PASS \
  --key-pass env:KS_PASS \
  --out "$OUT_APK" \
  "$BUILD_DIR/aligned.apk"

"$APKSIGNER" verify --print-certs "$OUT_APK" >/dev/null
mkdir -p "$DIST_DIR"
cp "$OUT_APK" "$DIST_DIR/indexval.apk"

# ---------- 7. 自检 ----------
say "自检"
"$AAPT2" dump badging "$OUT_APK" | grep -E "^(package|application-label|sdkVersion|targetSdkVersion|launchable-activity)" || true
ls -lh "$OUT_APK" "$DIST_DIR/indexval.apk"
say "完成：$DIST_DIR/indexval.apk"
say "安装：把 APK 传到手机（或打开 https://shichehu.github.io/indexval/indexval.apk）后点击安装；"
say "      USB 调试连接时可运行：adb install -r \"$DIST_DIR/indexval.apk\""

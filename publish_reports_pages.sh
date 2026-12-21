#!/usr/bin/env bash
# =============================================================================
# 功能：
#   把 reports/ 发布到 GitHub Pages。
#
# 做法：
#   - 将当前 GitHub 仓库切换为 public（GitHub Pages 需要公开仓库/公开站点）；
#   - 把 reports/ 的全部文件推到一个独立的 gh-pages 分支；
#   - 启用/更新 GitHub Pages，站点根目录为 gh-pages 分支的 /。
#
# 用法：
#   ./publish_reports_pages.sh
#   ./publish_reports_pages.sh reports     # 指定报告目录
#
# 前置条件：
#   - 已安装并登录 GitHub CLI（gh auth login）；GitHub Actions 中可用
#     GH_TOKEN 环境变量代替本地登录
#   - 当前目录是一个已关联 GitHub origin 的 git 仓库
#   - 已生成 reports/index.html
#
# 注意：
#   - 仓库会变为 public，代码和配置对所有人可见；不要放密钥/个人信息。
#   - gh-pages 分支每次都是新的单提交并 force push，避免报告历史无限膨胀。
#   - 首次发布后 GitHub Pages 可能需要 1–2 分钟才生效。
#   - 在 Actions 里运行时，Pages 设置更新失败只警告不失败（页面通常仍能部署）。
# =============================================================================

set -euo pipefail

REPORT_DIR="${1:-reports}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

say() {
  printf '\n\033[1;34m==> %s\033[0m\n' "$*"
}

die() {
  printf '\n\033[1;31m错误：%s\033[0m\n' "$*" >&2
  exit 1
}

[ -f "$REPORT_DIR/index.html" ] || die "找不到 $REPORT_DIR/index.html，请先运行：python -m indexval.cli report"
command -v gh >/dev/null 2>&1 || die "没有找到 GitHub CLI，请先运行：brew install gh"
git rev-parse --show-toplevel >/dev/null 2>&1 || die "当前目录不是 git 仓库"

gh auth status >/dev/null 2>&1 || die "GitHub CLI 未登录，请先运行：gh auth login"
gh auth setup-git >/dev/null

OWNER_REPO="$(gh repo view --json nameWithOwner --jq .nameWithOwner)"
OWNER="${OWNER_REPO%%/*}"
REPO="${OWNER_REPO##*/}"
# GitHub Actions 的 GITHUB_TOKEN 不能调用 /user（安装令牌），此时用触发者身份提交。
LOGIN="${GITHUB_ACTOR:-}"
if [ -z "$LOGIN" ]; then
  LOGIN="$(gh api user --jq .login 2>/dev/null || true)"
fi
[ -n "$LOGIN" ] || LOGIN="github-actions"
USER_ID="$(gh api user --jq .id 2>/dev/null || true)"
AUTHOR_EMAIL="${USER_ID:+${USER_ID}+}${LOGIN}@users.noreply.github.com"

VISIBILITY="$(gh repo view "$OWNER_REPO" --json visibility --jq .visibility)"
if [ "$VISIBILITY" != "PUBLIC" ]; then
  say "把 $OWNER_REPO 切换为 public（GitHub Pages 需要）"
  gh repo edit "$OWNER_REPO" \
    --visibility public \
    --accept-visibility-change-consequences
fi

say "把 $REPORT_DIR/ 发布到 gh-pages 分支"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
cp -R "$REPORT_DIR"/. "$TMP_DIR"/
# 站点根目录同时提供安卓 App 下载（汇总页页脚链接 indexval.apk）
if [ -f "$PROJECT_DIR/android/indexval.apk" ]; then
  cp "$PROJECT_DIR/android/indexval.apk" "$TMP_DIR/indexval.apk"
fi
touch "$TMP_DIR/.nojekyll"

(
  cd "$TMP_DIR"
  git init -b gh-pages >/dev/null
  git remote add origin "https://github.com/$OWNER_REPO.git"
  git add -A
  git -c user.name="$LOGIN" \
      -c user.email="$AUTHOR_EMAIL" \
      commit -m "Publish reports $(date '+%Y-%m-%d %H:%M')" >/dev/null
  git -c http.version=HTTP/1.1 \
      -c http.postBuffer=524288000 \
      push --force origin gh-pages
)

say "启用/更新 GitHub Pages"
PAGES_JSON='{"build_type":"legacy","source":{"branch":"gh-pages","path":"/"}}'
pages_ok=1
if gh api "repos/$OWNER_REPO/pages" >/dev/null 2>&1; then
  printf '%s' "$PAGES_JSON" | gh api -X PUT "repos/$OWNER_REPO/pages" --input - >/dev/null || pages_ok=0
else
  printf '%s' "$PAGES_JSON" | gh api -X POST "repos/$OWNER_REPO/pages" --input - >/dev/null || pages_ok=0
fi
if [ "$pages_ok" -ne 1 ]; then
  if [ "${GITHUB_ACTIONS:-}" = "true" ]; then
    say "警告：更新 Pages 设置失败（可能缺少 pages:write 权限）；gh-pages 已推送，页面通常仍会更新"
  else
    die "更新 GitHub Pages 设置失败"
  fi
fi

PAGES_URL="https://$(printf '%s' "$OWNER" | tr '[:upper:]' '[:lower:]').github.io/$REPO/"
say "完成：$PAGES_URL"
say "首次发布可能需要 1–2 分钟；若 404，请稍后刷新，或在 GitHub Settings → Pages 查看构建状态。"

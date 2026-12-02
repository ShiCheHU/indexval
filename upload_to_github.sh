#!/usr/bin/env bash
# =============================================================================
# 功能：
#   把当前项目上传到 GitHub（方式一：GitHub CLI）。
#   - 首次运行：git init → commit → gh repo create → push
#   - 以后运行：commit 当前改动 → push 到已有 origin
#
# 用法：
#   ./upload_to_github.sh                 # 仓库名默认 indexval，私有
#   ./upload_to_github.sh my-repo         # 指定仓库名，私有
#   ./upload_to_github.sh my-repo --public
#
# 前置条件：
#   - 已安装 git
#   - 已安装 GitHub CLI：brew install gh
#   - 首次运行会调用 gh auth login 做浏览器登录
#
# 注意：
#   - data/、reports/ 等生成目录由 .gitignore 排除，不会上传。
#   - 不会 force push；如果远程已有历史，脚本会停下来提示你先 pull/rebase。
# =============================================================================

set -euo pipefail

REPO_NAME="${1:-indexval}"
VISIBILITY="${2:---private}"

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

say() {
  printf '\n\033[1;34m==> %s\033[0m\n' "$*"
}

die() {
  printf '\n\033[1;31m错误：%s\033[0m\n' "$*" >&2
  exit 1
}

case "$VISIBILITY" in
  --private|--public) ;;
  *)
    die "第二个参数只能是 --private 或 --public，当前为：$VISIBILITY"
    ;;
esac

command -v git >/dev/null 2>&1 || die "没有找到 git，请先安装 Xcode Command Line Tools 或 git"
command -v gh >/dev/null 2>&1 || die "没有找到 GitHub CLI，请先运行：brew install gh"

# 登录 GitHub（已登录则跳过）
if ! gh auth status >/dev/null 2>&1; then
  say "需要登录 GitHub，请在浏览器中完成授权"
  gh auth login
fi
gh auth setup-git >/dev/null

# 初始化仓库
if [ ! -d .git ]; then
  say "初始化本地 git 仓库"
  git init -b main
fi

# 缺少 git 作者信息时，用 GitHub 账号信息补上（只写入本仓库）
if ! git config user.name >/dev/null 2>&1; then
  login="$(gh api user --jq .login)"
  git config user.name "$login"
fi
if ! git config user.email >/dev/null 2>&1; then
  login="$(gh api user --jq .login)"
  user_id="$(gh api user --jq .id)"
  git config user.email "${user_id}+${login}@users.noreply.github.com"
fi

# 确保忽略本地数据和生成报告
if [ ! -f .gitignore ]; then
  cat > .gitignore <<'EOF'
__pycache__/
*.py[cod]
*.egg-info/
.pytest_cache/
.venv/
venv/
build/
dist/
data/
reports/
logs/
.DS_Store
.claude/
EOF
fi

if [ -f "估值.jpg" ] && ! git check-ignore -q "估值.jpg" 2>/dev/null; then
  printf '\033[1;33m提示：估值.jpg 会被提交；如果它包含个人信息，请先加入 .gitignore。\033[0m\n'
fi

say "添加文件（data/、reports/ 不会进入 Git）"
git add .

if git ls-files --cached | grep -qE '^(data|reports)/'; then
  die "检测到 data/ 或 reports/ 被加入暂存区。请先运行：git rm -r --cached data reports"
fi

# 提交
if git rev-parse --verify HEAD >/dev/null 2>&1; then
  if git diff --cached --quiet; then
    say "没有新的改动需要提交"
  else
    say "提交改动"
    git commit -m "Update index valuation tool"
  fi
else
  say "创建首次提交"
  git commit -m "Initial commit: index valuation tool"
fi
git branch -M main

# 配置远程
login="$(gh api user --jq .login)"

if git remote get-url origin >/dev/null 2>&1; then
  say "使用已有 origin：$(git remote get-url origin)"
else
  if gh repo view "$login/$REPO_NAME" >/dev/null 2>&1; then
    say "GitHub 上已存在 $login/$REPO_NAME，添加为 origin"
    git remote add origin "https://github.com/$login/$REPO_NAME.git"
  else
    say "在 GitHub 创建仓库 $login/$REPO_NAME（$VISIBILITY）"
    if ! gh repo create "$REPO_NAME" "$VISIBILITY" --source=. --remote=origin --push; then
      die "创建/推送仓库失败。请检查网络和 gh 登录状态，然后重新运行本脚本。"
    fi
    url="$(gh repo view --json url --jq .url)"
    say "完成：$url"
    exit 0
  fi
fi

say "推送到 GitHub"
if ! git push -u origin main; then
  die "push 失败。若远程已有历史，请先运行 git pull --rebase origin main；不要直接 force push。"
fi

url="$(gh repo view --json url --jq .url)"
say "完成：$url"

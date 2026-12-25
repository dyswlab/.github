#!/bin/sh
# 检查标准输入里有没有禁止的对话链接；有就打印命中的行并返回 1。
# 用法：check-links.sh < 文本
dir=$(dirname "$0")
rules="$dir/forbidden-links.regex"
[ -f "$rules" ] || exit 0
pattern=$(grep -v '^#' "$rules" | grep -v '^[[:space:]]*$' | paste -sd'|' -)
[ -n "$pattern" ] || exit 0
hits=$(grep -inE "$pattern")
if [ -n "$hits" ]; then
  printf '%s\n' "$hits"
  exit 1
fi
exit 0

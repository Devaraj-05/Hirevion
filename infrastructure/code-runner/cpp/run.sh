#!/bin/sh
# stdin: the nonce, the candidate's file and our driver (base64), then a line for each case.
cd /tmp || exit 90
IFS= read -r NONCE
IFS= read -r source
IFS= read -r driver
printf %s "$source" | base64 -d > solution.cpp
printf %s "$driver" | base64 -d > main.cpp
if ! g++ -std=c++20 -O1 -w -o /tmp/run main.cpp > log 2>&1; then
  printf '\n%s -1 compile64 %s\n' "$NONCE" "$(head -c 3000 log | base64 | tr -d '\n')"
  exit 0
fi
# From here on it is the candidate's own code that takes the time.
printf '\n%s -1 loading null\n' "$NONCE"
exec /tmp/run "$NONCE"

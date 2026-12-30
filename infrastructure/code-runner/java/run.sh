#!/bin/sh
# stdin: the nonce, the candidate's file and our driver (base64), then a line for each case.
cd /tmp || exit 90
IFS= read -r NONCE
IFS= read -r source
IFS= read -r driver
printf %s "$source" | base64 -d > Solution.java
printf %s "$driver" | base64 -d > Main.java
if ! javac -encoding UTF-8 -proc:none -nowarn -J-Xmx256m -J-XX:TieredStopAtLevel=1 -d /tmp/out Main.java Solution.java > log 2>&1; then
  printf '\n%s -1 compile64 %s\n' "$NONCE" "$(head -c 3000 log | base64 | tr -d '\n')"
  exit 0
fi
# From here on it is the candidate's own code that takes the time.
printf '\n%s -1 loading null\n' "$NONCE"
exec java -Xmx256m -Xss64m -XX:+UseSerialGC -XX:TieredStopAtLevel=1 -cp /tmp/out Main "$NONCE"

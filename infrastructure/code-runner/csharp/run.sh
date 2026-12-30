#!/bin/sh
# stdin: the nonce, the candidate's file and our driver (base64), then a line for each case.
cd /tmp || exit 90
IFS= read -r NONCE
IFS= read -r source
IFS= read -r driver
printf %s "$source" | base64 -d > Solution.cs
printf %s "$driver" | base64 -d > Program.cs
if ! dotnet /opt/roslyn/csc.dll -noconfig @/opt/refs.rsp -nologo -nowarn:CS* -langversion:latest -optimize+ -out:/tmp/app.dll Program.cs Solution.cs > log 2>&1; then
  printf '\n%s -1 compile64 %s\n' "$NONCE" "$(head -c 3000 log | base64 | tr -d '\n')"
  exit 0
fi
cp /opt/app.runtimeconfig.json /tmp/app.runtimeconfig.json
# From here on it is the candidate's own code that takes the time.
printf '\n%s -1 loading null\n' "$NONCE"
exec dotnet /tmp/app.dll "$NONCE"

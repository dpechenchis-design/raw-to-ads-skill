#!/bin/bash
# usage: put.sh FILE  then lines "start len url" on stdin
FILE="$1"; ok=1
while read -r s l u; do
  for try in 1 2 3; do
    tail -c +$((s + 1)) "$FILE" | head -c "$l" | curl -fsS -L -X PUT "$u" -H 'x-amz-acl: private' -H 'Content-Type: video/mp4' --data-binary @- -o /dev/null && break
    [ $try = 3 ] && { echo "FAIL $(basename "$FILE") part@$s"; ok=0; }
  done &
done
wait
echo "DONE $(basename "$FILE")"

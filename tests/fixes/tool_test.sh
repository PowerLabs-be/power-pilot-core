#!/usr/bin/env bash
# Test fixes.sh with a made-up Home Assistant of one file. Needs no network.
#
#   tests/fixes/tool_test.sh
set -euo pipefail

tool="$(cd "$(dirname "$0")" && pwd)/${TOOL:-../../fixes.sh}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.com
export GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.com
export GIT_CONFIG_GLOBAL=/dev/null GIT_EDITOR=true

count=0
ok() { count=$((count + 1)); echo "ok    $1"; }
bad() { echo "FAIL  $1"; echo "$out"; exit 1; }
# Run fixes.sh and look for a text in what it says
says() { # <exit code> <text> <arguments...>
  local code=0 want="$1" text="$2"
  shift 2
  out="$(./fixes.sh "$@" 2>&1)" || code=$?
  [[ "$code" == "$want" && "$out" == *"$text"* ]] || bad "$* gives $code, wanted $want: $text"
  ok "$*: ${text:-exit $want}"
}

# ---- Home Assistant: the same code in two functions, like in many places -----
up="$tmp/upstream"
git init --quiet -b dev "$up"
git -C "$up" config uploadpack.allowAnySHA1InWant true
part() { printf 'def %s():\n    a = 1\n    b = 2\n    c = 3\n    d = 4\n    e = 5\n    f = 6\n    g = 7\n    return %s\n\n\n' "$1" "$1"; }
write() { for name in "$@"; do part "$name"; done >"$up/code.py"; }
release() { git -C "$up" add -A; git -C "$up" commit --quiet --allow-empty -m "$1"; git -C "$up" tag "$1"; }
write user zeroconf other
echo one >"$up/second.txt"
release 1.0
sed -i.bak 's/return other/return fixed/' "$up/code.py" && rm "$up/code.py.bak"
git -C "$up" commit --quiet -am "Fix other (#12)"
backport="$(git -C "$up" rev-parse HEAD)"
echo two >"$up/second.txt"
git -C "$up" commit --quiet -am "Part of a pull request"
part_of="$(git -C "$up" rev-parse HEAD)"
git -C "$up" switch --quiet -c side && echo x >"$up/side.txt" && git -C "$up" add -A && git -C "$up" commit --quiet -m side
git -C "$up" switch --quiet dev && git -C "$up" merge --quiet --no-ff -m "Merge side" side
merge="$(git -C "$up" rev-parse HEAD)"
# One function more in front: the old place of zeroconf is now in user
write first user zeroconf other
sed -i.bak 's/return other/return fixed/' "$up/code.py" && rm "$up/code.py.bak"
release 1.1

# ---- Our repository ----------------------------------------------------------
mkdir -p "$tmp/ours/fixes"
cp "$tool" "$tmp/ours/fixes.sh"
cd "$tmp/ours"
cat >fixes/config.sh <<EOF
UPSTREAM_URL="file://$up"
PINNED="\${PINNED:-\$(cat pin)}"
EOF
echo 1.0 >pin
commit() { git -C work commit --quiet -am "$1"; }
# Change one line in one function
change() { # <function> <from> <to>
  awk -v f="def $1():" -v from="$2" -v to="$3" \
    '/^def /{in_f=($0==f)} in_f && index($0, from){sub(from, to)} {print}' work/code.py >new.py
  mv new.py work/code.py
}
patches() { find fixes -name '*.patch' | wc -l | tr -d ' '; }
is() { [[ "$2" == "$3" ]] || { out="$2"; bad "$1, wanted $3"; }; ok "$1"; }

# Which function has a text?
where() { awk -v text="$1" '/^def /{f=$2} index($0, text){print f}' work/code.py; }

# ---- Make a fix --------------------------------------------------------------
says 0 "" check
says 1 "nothing to save" save
says 0 "1.0 with 0 fixes" open
change zeroconf "d = 4" "d = 44"
says 1 "not committed" check
says 1 "not committed" save
commit "Fix zeroconf"
says 1 "not in fixes/. To keep them" check
says 1 "not in fixes/. To keep them" open
says 0 "1 fixes, made for 1.0" save
says 0 "fits:        0001-Fix-zeroconf.patch" check
before="$(cat fixes/*.patch)"
says 0 "1.0 with 1 fixes" open
says 0 "1 fixes" save
is "saving again changes nothing" "$(cat fixes/*.patch)" "$before"

# ---- Take over a fix ---------------------------------------------------------
says 1 "not the address or the full id" backport "${backport:0:9}"
says 1 "not the address or the full id" backport https://github.com/home-assistant/core/pull/12
says 1 "one part of a fix" backport "$part_of"
says 1 "only joins two branches" backport "$merge"
says 1 "there is no commit" backport 0123456789012345678901234567890123456789
says 0 "Added" backport "https://github.com/home-assistant/core/commit/$backport?w=1#diff"
says 0 "2 fixes" save
change zeroconf "d = 44" "d = 444" && commit "On top of the first fix"
echo own >work/new.txt && git -C work add -A && commit "A new file"
git -C work rm --quiet second.txt && commit "Without the second file"
chmod +x work/code.py && commit "Only a file mode"
says 0 "6 fixes" save
says 0 "fits:        0005-Without" check
is "every fix fits, also a file mode" "$(grep -c '^fits' <<<"$out")" 6

# ---- A new version -----------------------------------------------------------
says 1 "" check 1.1
is "a fix that lands in another function is not called fitting" "$(grep 0001 <<<"$out")" \
  "moved:       0001-Fix-zeroconf.patch fits after ./fixes.sh update 1.1"
is "a fix that upstream has" "$(grep 0002 <<<"$out")" \
  "in upstream: 0002-Fix-other-12.patch is part of 1.1, it can go"
is "a fix on top of another one" "$(grep 0003 <<<"$out" | cut -c-6)" "moved:"
is "a change in a file that is not there in the same form" "$(grep 0005 <<<"$out" | cut -c-9)" "conflict:"
is "looking at another version leaves work/ alone" "$(git -C work status --porcelain)" ""
# A patch that somebody downloaded from GitHub has short ids
cp -R fixes "$tmp/fixes.full"
for fix in fixes/*.patch; do
  sed -E 's/^(index [0-9a-f]{10})[0-9a-f]*(\.\.[0-9a-f]{10})[0-9a-f]*/\1\2/' "$fix" >new && mv new "$fix"
done
is "short ids" "$(grep -c '^index [0-9a-f]\{10\}\.\.[0-9a-f]\{10\} 100644$' fixes/0001-*.patch)" 1
says 0 "fits:        0001" check
says 1 "moved:       0001" check 1.1
sed '/^index /d' "$tmp"/fixes.full/0001-*.patch >"$(echo fixes/0001-*.patch)"
says 1 "0001-Fix-zeroconf.patch" check
is "a patch without ids is not called fitting" "$(grep -c '^fits.*0001' <<<"$out")" 0
rm -r fixes && mv "$tmp/fixes.full" fixes
# The version is changed first, the wrong order
echo 1.1 >pin
says 1 "moved:" check
rm -rf work
says 1 "was not made for 1.1" open
is "nothing looks open after that" "$(git -C work branch --list fixes)" ""
PINNED=1.0 says 0 "1.0 with 6 fixes" open
says 1 "does not fit on 1.1" update 1.1
says 1 "git is not finished" save
says 1 "git is not finished" check
git -C work rm --quiet second.txt && git -C work rebase --continue >/dev/null 2>&1
says 0 "5 fixes, made for 1.1" save
is "the fix is in the right function" "$(where "d = 444")" "zeroconf():"
says 0 "fits:        0002-On-top" check
says 1 "Home Assistant has no version 9.9" check 9.9

# ---- Somebody changes fixes/ -------------------------------------------------
mv fixes/0001-*.patch "$tmp/"
says 1 "fixes/ changed since work/ was made" save
mv "$tmp"/0001-*.patch fixes/
says 0 "5 fixes" save
rm fixes/0005-*.patch
says 0 "4 fixes" open
is "a removed fix does not come back" "$(git -C work log --oneline 1.1.. | grep -c "file mode" || true)" 0
rm fixes/*.patch
git -C "$up" commit --quiet --allow-empty -m "Nothing"
echo three >"$up/third.txt" && git -C "$up" add -A && git -C "$up" commit --quiet -m "Add a third file (#13)"
says 0 "Added" backport "$(git -C "$up" rev-parse HEAD)"
says 0 "1 fixes, made for 1.1" save
is "also not with a backport" "$(patches)" 1
# All fixes are gone and the version is raised: the next one starts on the new version
rm fixes/*.patch
release 1.2
echo 1.2 >pin
echo four >"$up/fourth.txt" && git -C "$up" add -A && git -C "$up" commit --quiet -m "Add a fourth file (#14)"
says 0 "Added" backport "$(git -C "$up" rev-parse HEAD)"
says 0 "1 fixes, made for 1.2" save

echo "ALL $count PASSED"

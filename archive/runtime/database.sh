#!/bin/bash
set -euo pipefail
umask 077
base=${NEO4J_DIST_PARENT:?Point to the parent of neo4j-community-5.26.32}
export JAVA_HOME=${JAVA_HOME:?Use Java 21}
export NEO4J_HOME="$PWD/database" NEO4J_CONF="$PWD/database/conf"
export PATH="$JAVA_HOME/bin:$PATH"
test -f ledger.py && test -f measure.py || exit 1
test "$(uname -s)" = Linux
command -v ss >/dev/null
mkdir -p "$PWD/native"
export TMPDIR="$PWD/native"
export JAVA_TOOL_OPTIONS="-Djna.tmpdir=$TMPDIR -Djava.io.tmpdir=$TMPDIR -Duser.home=$TMPDIR --add-opens=java.base/java.nio=ALL-UNNAMED --add-opens=java.base/java.io=ALL-UNNAMED --add-opens=java.base/sun.nio.ch=ALL-UNNAMED"
if [[ "$1" = init ]]; then
    test -z "$(ss -ltnH 'sport = :17696')"
    test ! -e db.auth
    mkdir database
    cp -r "$base/neo4j-community-5.26.32/bin" database/
    ln -s "$base/neo4j-community-5.26.32/lib" database/lib
    mkdir database/{conf,import,plugins,run,logs,data}
    cat >database/conf/neo4j.conf <<CONF
server.default_listen_address=127.0.0.1
server.bolt.enabled=true
server.bolt.listen_address=127.0.0.1:17696
server.bolt.advertised_address=127.0.0.1:17696
server.http.enabled=false
server.https.enabled=false
server.memory.heap.initial_size=512m
server.memory.heap.max_size=1024m
server.memory.pagecache.size=256m
dbms.security.auth_enabled=true
dbms.usage_report.enabled=false
CONF
    python3 -c 'import secrets;print(secrets.token_hex(32))' > db.auth
    database/bin/neo4j-admin dbms set-initial-password "$(cat db.auth)" > dbinit.log
    database/bin/neo4j start
elif [[ "$1" = stop || "$1" = status || "$1" = start ]]; then
    test -d database/data && test -f db.auth || exit 1
    if [[ "$1" = stop ]]; then
        pid=$(cat database/run/neo4j.pid)
        test "$(stat -c %u /proc/$pid)" = "$(id -u)"
        grep -aFq "$PWD/database" "/proc/$pid/cmdline"
    fi
    database/bin/neo4j "$1"
else exit 1
fi

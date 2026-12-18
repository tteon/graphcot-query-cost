"""Embedded private Neo4j for contract tests. Only developer-defined queries enter tx.execute."""

import os
import tempfile
from contextlib import contextmanager
import jpype as j

LOAD = """
UNWIND $rows AS r
MERGE (s:Account {g:$g,id:r[2]})
MERGE (d:Account {g:$g,id:r[3]})
CREATE (s)-[:PAY {ms:r[0],id:r[1]}]->(d)
"""
REGISTER = """
UNWIND $regs AS r
MERGE (s:Account {g:$g,id:r[0]})
MERGE (d:Account {g:$g,id:r[1]})
CREATE (s)-[:SETTLES_TO]->(d)
"""
LIST = """
MATCH (:Account {g:$g,id:1})-[e:PAY]->(r:Account {g:$g})
WHERE $lo<=e.ms AND e.ms<$hi AND e.ms<$until
AND (e.ms>$ms OR (e.ms=$ms AND e.id>$last))
RETURN e.id AS eid, e.ms AS ts,r.id AS rid ORDER BY ts,eid LIMIT $take
"""
WITNESS = """
MATCH (:Account {g:$g,id:2})-[t:PAY]->(:Account {g:$g,id:$who})
WHERE $ts<t.ms AND t.ms<=$ts+$day AND t.ms<$until
RETURN t.id AS tid ORDER BY t.ms,t.id LIMIT 1
"""
INSPECT = """
MATCH (:Account {g:$g,id:1})-[e:PAY {id:$eid}]->(r:Account {g:$g})
WHERE $lo<=e.ms AND e.ms<$hi AND e.ms<$until
"""
DETAIL = """
OPTIONAL MATCH (r)-[:SETTLES_TO]->(s:Account {g:$g})
OPTIONAL MATCH (r)-[q:PAY]->(d:Account {g:$g})
WHERE e.ms<q.ms AND q.ms<$until
RETURN e.id AS eid, r.id AS rid,t.id AS tid,s.id AS sid,q.id AS qid,d.id AS did
ORDER BY q.ms,q.id LIMIT 1
"""
FIRST = """
MATCH (:Account {g:$g,id:1})-[e:PAY]->(r:Account {g:$g})
WHERE $lo<=e.ms AND e.ms<$hi AND e.ms<$until
"""
# Retain the earliest undecidable row so that a later hit cannot mask a coverage gap.
PREDICATES = {
    "id": "AND r.id=$rid WITH e,r,null AS t,false AS missing ",
    "linked": """
    OPTIONAL MATCH (:Account {g:$g,id:2})-[t:PAY]->(r)
    WHERE e.ms<t.ms AND t.ms<=e.ms+$day AND t.ms<$until
    WITH e,r,t, t IS NULL AND $until<=e.ms+$day AS missing
    WHERE t IS NOT NULL OR missing
    """,
}
ORDER = " ORDER BY e.ms,e.id,t.ms,t.id LIMIT 1 "
SELECT = "RETURN e.id AS eid, r.id AS rid,t.id AS tid,missing"
QUERIES = {key: FIRST + value + ORDER for key, value in PREDICATES.items()}


def convert(value):
    if isinstance(value, list):
        result = j.java.util.ArrayList()
        for item in value:
            result.add(convert(item))
        return result
    if isinstance(value, int):
        return j.JLong(value)
    return value


class Embedded:
    def __init__(self, db):
        self.db = db
        self.loaded = set()
        self.profiling = False
        self.hits = 0
        self.operators = set()

    def _execute(self, text, parameters):
        params = j.java.util.HashMap()
        for key, val in parameters.items():
            params.put(key, convert(val))
        with self.db.beginTx(10, j.java.util.concurrent.TimeUnit.SECONDS) as tx:
            result = tx.execute(("PROFILE " if self.profiling else "") + text, params)
            try:
                output = []
                while result.hasNext():
                    row = result.next()
                    output.append(
                        {
                            str(k): int(row.get(k)) if row.get(k) is not None else None
                            for k in row.keySet()
                        }
                    )
                if self.profiling:
                    todo = [result.getExecutionPlanDescription()]
                    while todo:
                        op = todo.pop()
                        self.operators.add(str(op.getName()))
                        self.hits += int(op.getProfilerStatistics().getDbHits())
                        todo.extend(list(op.getChildren()))
            finally:
                result.close()
            tx.commit()
            return output

    def load(self, g):
        if g.key in self.loaded:
            return
        if len({e.eid for e in g.edges}) != len(g.edges) or len(
            dict(g.settlements)
        ) != len(g.settlements):
            raise ValueError("Nonunique identifiers")
        self._execute(
            LOAD,
            dict(
                g=g.key,
                rows=[[e.ms, e.eid, e.src, e.dst] for e in g.edges if e.ms < g.until],
            ),
        )
        self._execute(REGISTER, dict(g=g.key, regs=[list(r) for r in g.settlements]))
        self.loaded.add(g.key)

    def read(self, g, text, **kw):
        params = g.params()
        if g.key not in self.loaded or set(params) & kw.keys():
            raise ValueError("Snapshot binding")
        return self._execute(text, params | kw)


@contextmanager
def embedded():
    if not j.isJVMStarted():
        j.startJVM(
            "-Xmx768m",
            "-XX:ActiveProcessorCount=2",
            classpath=os.environ["NEO4J_HOME"] + "/lib/*",
            convertStrings=True,
        )
    settings = j.JClass("org.neo4j.configuration.GraphDatabaseSettings")
    with tempfile.TemporaryDirectory(prefix="graphcot-fixture-") as tmp:
        builder = j.JClass("org.neo4j.dbms.api.DatabaseManagementServiceBuilder")(
            j.java.io.File(tmp).toPath()
        )
        builder.setConfig(settings.pagecache_memory, j.JLong(67108864))
        service = builder.build()
        try:
            db = Embedded(service.database("neo4j"))
            db._execute(
                "CREATE CONSTRAINT account IF NOT EXISTS FOR (n:Account) REQUIRE (n.g,n.id) IS UNIQUE",
                {},
            )
            yield db
        finally:
            service.shutdown()

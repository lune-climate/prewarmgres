#!/usr/bin/env python3
import argparse
import os
import time
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor, as_completed

import psycopg_pool
from psycopg import sql
from tqdm import tqdm


def log(message: str) -> None:
    tqdm.write(message)


@dataclass
class PostgresConfig:
    host: str
    user: str
    password: str
    database: str
    port: int = 5432


@dataclass
class Args:
    concurrency: int
    postgres: PostgresConfig
    relations: list[str]


def parse_args() -> Args:
    parser = argparse.ArgumentParser(description="Prewarm PostgreSQL connections")
    parser.add_argument(
        "-c",
        "--concurrency",
        type=int,
        default=4,
        help="Number of concurrent connections (default: 4)",
    )
    parser.add_argument(
        "relations",
        nargs="*",
        help="Specific relations to process (schema.table format). If none provided, all accessible relations will be processed.",
    )

    args = parser.parse_args()
    pg_config = get_postgres_config()

    return Args(
        concurrency=args.concurrency, postgres=pg_config, relations=args.relations
    )


def get_postgres_config() -> PostgresConfig:
    """Get PostgreSQL configuration from PG* environment variables."""
    host = os.environ["PGHOST"]
    user = os.environ["PGUSER"]
    password = os.environ["PGPASSWORD"]
    database = os.environ["PGDATABASE"]
    port = int(os.environ.get("PGPORT", "5432"))

    return PostgresConfig(
        host=host, user=user, password=password, database=database, port=port
    )


def create_connection_pool(
    pg_config: PostgresConfig, max_size: int
) -> psycopg_pool.ConnectionPool:
    """Create a thread-safe connection pool for PostgreSQL."""
    conninfo = f"host={pg_config.host} port={pg_config.port} user={pg_config.user} password={pg_config.password} dbname={pg_config.database} application_name=prewarmgres"

    return psycopg_pool.ConnectionPool(
        conninfo=conninfo,
        max_size=max_size,
        min_size=1,
    )


def main():
    args = parse_args()
    with create_connection_pool(args.postgres, args.concurrency) as pool:
        relations = (
            [tuple(rel.split(".", 1)) for rel in args.relations]
            if args.relations
            else get_relations(pool)
        )
        run_with_pool(pool, args.concurrency, relations)


def count_relation(pool: psycopg_pool.ConnectionPool, relation: tuple[str, ...]) -> int:
    """Count rows in a single relation."""
    query = sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(*relation))
    with pool.connection() as conn:
        with conn.cursor() as cur:
            log(f"Counting {format_relation(relation)}...")
            cur.execute(query)
            row = cur.fetchone()
            assert row, f"No results for {query}"
            (count,) = row
            log(f"Counted {format_relation(relation)}: {count:,} rows")
            return count


def format_relation(relation: tuple[str, ...]) -> str:
    return ".".join(relation)


def prefetch_relation(
    pool: psycopg_pool.ConnectionPool,
    relation: tuple[str, ...],
    relation_total_count: int,
    total_progress: tqdm,
) -> int:
    """Prefetch all data from a relation with adaptive chunk sizing."""
    start_time = time.time()
    log(f"Prefetching {format_relation(relation)}...")
    count = 0
    with pool.connection() as conn:
        with conn.cursor(
            name=f"prefetch_{format_relation(relation).replace('.', '_')}"
        ) as cur:
            query = sql.SQL("SELECT * FROM {}").format(sql.Identifier(*relation))
            cur.execute(query)
            progress = tqdm(
                total=relation_total_count,
                desc=f"Prefetching {format_relation(relation)}",
            )
            chunk_size = 256
            while True:
                pre_fetch_time = time.time()
                rows = cur.fetchmany(chunk_size)
                fetch_time = time.time() - pre_fetch_time

                if not rows:
                    break

                total_progress.update(len(rows))
                progress.update(len(rows))
                count += len(rows)

                # Adjust chunk size based on timing so that we can report the progress
                # reasonably often.
                #
                # Why different values we compare against in these two conditions? To reduce
                # chunk size flickering (yeah it may not matter here). See: "hysteresis".
                if fetch_time < 1.0:
                    chunk_size *= 2
                elif fetch_time > 2.0:
                    chunk_size = max(1, chunk_size // 2)
            progress.close()
    total_time = time.time() - start_time
    log(
        f"Finished prefetching {format_relation(relation)}: {count:,} rows, took {total_time:,} seconds"
    )
    return count


def run_with_pool(
    pool: psycopg_pool.ConnectionPool,
    concurrency: int,
    relations: list[tuple[str, ...]],
) -> None:
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        # Here we gather the counts
        futures = {
            executor.submit(count_relation, pool, relation): relation
            for relation in relations
        }
        counts: dict[tuple[str, ...], int] = {}
        for future in tqdm(as_completed(futures), total=len(futures), desc="Counting"):
            relation = futures[future]
            count = future.result()
            counts[relation] = count

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        total_count = sum(counts.values())
        total_progress = tqdm(total=total_count, desc="Prefetching (total)")
        futures = {
            executor.submit(
                prefetch_relation, pool, relation, counts[relation], total_progress
            ): relation
            for relation in relations
        }
        for future in as_completed(futures):
            relation = futures[future]
            _ = future.result()
        total_progress.close()


def get_relations(pool: psycopg_pool.ConnectionPool) -> list[tuple[str, str]]:
    """Get all relations from the database."""
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                -- Readable by the current user
                SELECT oid
                FROM (
                    SELECT oid, unnest(relacl)::TEXT as aclist
                    FROM pg_class
                    WHERE relacl IS NOT NULL
                ) sub
                WHERE aclist ILIKE current_user || '%'

                UNION

                -- Owned by the current user
                SELECT oid
                FROM pg_class c
                WHERE EXISTS (
                    SELECT 1
                    FROM pg_roles r
                    WHERE
                        rolname = current_user
                        AND c.relowner = r.oid
                    LIMIT 1
                )
            """)
            oids = [row[0] for row in cur.fetchall()]
            assert oids, oids

            cur.execute(
                """
                SELECT
                    n.nspname,
                    c.relname
                FROM pg_class c
                JOIN pg_namespace n ON c.relnamespace = n.oid
                WHERE c.oid = ANY(%(oids)s)
            """,
                {"oids": oids},
            )

            return cur.fetchall()


if __name__ == "__main__":
    main()

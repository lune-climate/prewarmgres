prewarmgres
===========

A tool to prewarm a Postgres database by prefetching data from all its tables.
The tool displays progress as it goes so you can have some idea when it's
going to finish.

An example use case is you just restored an RDS database from a snapshot on AWS,
because (per `the documentation
<https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_RestoreFromSnapshot.html>`_):

    You can use the restored DB instance as soon as its status is available.
    The DB instance continues to load data in the background. This is known as
    lazy loading.

    If you access data that hasn't been loaded yet, the DB instance immediately
    downloads the requested data from Amazon S3, and then continues loading the
    rest of the data in the background. For more information, see Amazon EBS
    snapshots.

    To help mitigate the effects of lazy loading on tables to which you require
    quick access, you can perform operations that involve full-table scans, such
    as SELECT *. This allows Amazon RDS to download all of the backed-up table
    data from S3.

Note that using this tool may not be enough in some cases, see the "Current limitations"
section.

Prerequisites
-------------

#. `Install uv <https://docs.astral.sh/uv/getting-started/installation/>`_.

How to use it
-------------

1. Set the required PostgreSQL environment variables:

.. code-block:: bash

   export PGHOST=your-database-host
   export PGUSER=your-username
   export PGPASSWORD=your-password
   export PGDATABASE=your-database-name
   export PGPORT=5432  # Optional, defaults to 5432

2. Run the tool:

.. code-block:: bash

   uv run ./main.py

CLI reference
-------------

All the command-line parameters:

.. code-block:: bash

   > uv run ./main.py --help
   usage: main.py [-h] [-c CONCURRENCY] [relations ...]

   Prewarm PostgreSQL connections

   positional arguments:
     relations             Specific relations to process (schema.table format). If none provided, all accessible relations will be processed.

   options:
     -h, --help            show this help message and exit
     -c, --concurrency CONCURRENCY
                           Number of concurrent connections (default: 4)

Current limitations
-------------------

* We observed that in specific cases (select tables and query patterns) some queries
  remained very slow even after fetching all the DB data with this tool. They weren't
  reliably slow either, just very slow every now and then.

  Reindexing these tables (with ``REINDEX TABLE CONCURRENTLY XXX`` to avoid blocking
  other transactions) helped but why exactly – we don't know.

Alternatives
------------

* `PrewarmRDSPostgres <https://github.com/robins/PrewarmRDSPostgres>`_ - a set of SQL queries
  using a different mechanism, perhaps more comprehensive, no progress indication.

License
-------

MIT

"""Database tables for one local Noema workspace."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
    ref TEXT PRIMARY KEY, state BLOB NOT NULL, status TEXT NOT NULL, target TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS project_records(
  project TEXT NOT NULL, kind TEXT NOT NULL, slot TEXT NOT NULL, ref TEXT NOT NULL,
  PRIMARY KEY(project,kind,slot));
CREATE TABLE IF NOT EXISTS final_samples(
  identity TEXT PRIMARY KEY, selection TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS project_status ON projects(status,ref);
CREATE TABLE IF NOT EXISTS components(
  id TEXT NOT NULL, version TEXT NOT NULL, ref TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL, PRIMARY KEY(id, version));
CREATE VIRTUAL TABLE IF NOT EXISTS component_words USING fts5(ref UNINDEXED, words);
CREATE TABLE IF NOT EXISTS component_index(
  ref TEXT PRIMARY KEY, version TEXT NOT NULL, composite INTEGER NOT NULL,
  inputs TEXT NOT NULL, outputs TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS component_categories(
  category TEXT NOT NULL, ref TEXT NOT NULL, PRIMARY KEY(category, ref));
CREATE TABLE IF NOT EXISTS output_index(type TEXT NOT NULL, ref TEXT NOT NULL, PRIMARY KEY(type, ref));
CREATE TABLE IF NOT EXISTS packages(ref TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS vocabularies(ref TEXT PRIMARY KEY, vocabulary_id TEXT NOT NULL, version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS methods(id TEXT PRIMARY KEY, ref TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS planning(ref TEXT PRIMARY KEY, request TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS receipts(key TEXT PRIMARY KEY, request TEXT NOT NULL, result TEXT);
CREATE TABLE IF NOT EXISTS goals(ref TEXT PRIMARY KEY, successor TEXT);
CREATE TABLE IF NOT EXISTS recent(seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vocabulary_terms(
  package_ref TEXT NOT NULL,
  id TEXT NOT NULL,
  kind TEXT NOT NULL,
  meaning_ref TEXT NOT NULL,
  PRIMARY KEY(package_ref,id,meaning_ref));
CREATE INDEX IF NOT EXISTS vocabulary_term_lookup
  ON vocabulary_terms(id,kind,package_ref);
CREATE TABLE IF NOT EXISTS vocabulary_labels(
  package_ref TEXT NOT NULL,
  id TEXT NOT NULL,
  meaning_ref TEXT NOT NULL,
  language TEXT NOT NULL,
  label TEXT NOT NULL,
  normalized TEXT NOT NULL,
  PRIMARY KEY(package_ref,id,meaning_ref,language,normalized));
CREATE INDEX IF NOT EXISTS vocabulary_label_exact ON vocabulary_labels(normalized);
CREATE UNIQUE INDEX IF NOT EXISTS vocabulary_identity
  ON vocabularies(vocabulary_id,version);
CREATE VIRTUAL TABLE IF NOT EXISTS vocabulary_words USING fts5(
  package_ref UNINDEXED,id UNINDEXED,meaning_ref UNINDEXED,language UNINDEXED,words,
  tokenize='unicode61');
CREATE TABLE IF NOT EXISTS frozen_plans(ref TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS executions(
        ref TEXT PRIMARY KEY, frozen TEXT NOT NULL, latest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS execution_events(
        seq INTEGER PRIMARY KEY, job TEXT NOT NULL, step TEXT NOT NULL,
        event TEXT NOT NULL, ref TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS execution_budgets(
    owner TEXT PRIMARY KEY, balance TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS delivery_producers(
    parent TEXT NOT NULL, step TEXT NOT NULL, draft TEXT NOT NULL, frozen TEXT NOT NULL,
    PRIMARY KEY(parent,step,draft));
CREATE TABLE IF NOT EXISTS delivery_receipts(
    request_key TEXT PRIMARY KEY, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS budget_extensions(
        request_key TEXT PRIMARY KEY, execution_ref TEXT NOT NULL, budget_ref TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS event_lookup
        ON execution_events(job,step,event,seq);
CREATE TABLE IF NOT EXISTS governance_events(
            seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS qualification_runs(
        ref TEXT PRIMARY KEY, package_ref TEXT NOT NULL, request_key TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS qualification_cases(
        run_ref TEXT NOT NULL, case_id TEXT NOT NULL, frozen_ref TEXT, outcome_ref TEXT,
        PRIMARY KEY(run_ref,case_id));
CREATE TABLE IF NOT EXISTS qualification_observations(
        judgment_ref TEXT PRIMARY KEY, seq INTEGER NOT NULL, run_ref TEXT NOT NULL,
        component_ref TEXT NOT NULL, realization_id TEXT NOT NULL, target TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS qualification_target
        ON qualification_observations(component_ref, realization_id, seq);
"""

-- KJS Lead Agent: leads tables for PostgreSQL.

-- Generated from backend/app/leads/models.py. Run once on the main site's database (or port to Alembic).

BEGIN;

CREATE TABLE IF NOT EXISTS leads_agent_status (
	id SERIAL NOT NULL, 
	last_heartbeat TIMESTAMP WITH TIME ZONE, 
	version VARCHAR(50), 
	info JSON NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS leads_blocklist (
	id SERIAL NOT NULL, 
	type VARCHAR(20) NOT NULL, 
	value VARCHAR(300) NOT NULL, 
	note VARCHAR(300), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (type, value)
);

CREATE TABLE IF NOT EXISTS leads_companies (
	id SERIAL NOT NULL, 
	name VARCHAR(300) NOT NULL, 
	normalized_name VARCHAR(300) NOT NULL, 
	search_text VARCHAR(700), 
	alert_at TIMESTAMP WITH TIME ZONE, 
	domain VARCHAR(253), 
	website VARCHAR(500), 
	country VARCHAR(2), 
	city VARCHAR(200), 
	address VARCHAR(500), 
	buyer_type VARCHAR(30), 
	products JSON NOT NULL, 
	units JSON NOT NULL, 
	description TEXT, 
	contact_form_url VARCHAR(500), 
	social_links JSON NOT NULL, 
	category VARCHAR(20) NOT NULL, 
	score INTEGER NOT NULL, 
	score_reasons JSON NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	assigned_to VARCHAR(100), 
	in_review BOOLEAN NOT NULL, 
	possible_duplicate_of INTEGER, 
	nurture_until DATE, 
	feedback VARCHAR(10), 
	follow_up_at TIMESTAMP WITH TIME ZONE, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (domain), 
	FOREIGN KEY(possible_duplicate_of) REFERENCES leads_companies (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_leads_companies_created_at ON leads_companies (created_at);

CREATE INDEX IF NOT EXISTS ix_leads_companies_score ON leads_companies (score);

CREATE INDEX IF NOT EXISTS ix_leads_companies_status ON leads_companies (status);

CREATE INDEX IF NOT EXISTS ix_leads_companies_in_review ON leads_companies (in_review);

CREATE INDEX IF NOT EXISTS ix_leads_companies_country ON leads_companies (country);

CREATE INDEX IF NOT EXISTS ix_leads_companies_category ON leads_companies (category);

CREATE INDEX IF NOT EXISTS ix_leads_companies_assigned_to ON leads_companies (assigned_to);

CREATE INDEX IF NOT EXISTS ix_leads_companies_normalized_name ON leads_companies (normalized_name);

CREATE INDEX IF NOT EXISTS ix_leads_companies_alert_at ON leads_companies (alert_at);

CREATE TABLE IF NOT EXISTS leads_search_tasks (
	id SERIAL NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	products JSON NOT NULL, 
	units JSON NOT NULL, 
	locations JSON NOT NULL, 
	countries JSON NOT NULL, 
	buyer_types JSON NOT NULL, 
	languages JSON NOT NULL, 
	keywords JSON NOT NULL, 
	exclude_keywords JSON NOT NULL, 
	sources JSON NOT NULL, 
	directory_urls JSON NOT NULL, 
	feed_urls JSON DEFAULT '[]', 
	fairs JSON DEFAULT '[]', 
	schedule_minutes INTEGER NOT NULL, 
	keep_rule VARCHAR(20) NOT NULL, 
	keep_min_score INTEGER NOT NULL, 
	min_score INTEGER NOT NULL, 
	max_companies_per_run INTEGER NOT NULL, 
	enabled BOOLEAN NOT NULL, 
	next_run_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	last_run_at TIMESTAMP WITH TIME ZONE, 
	created_by VARCHAR(100), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS leads_suppression (
	key_hash VARCHAR(64) NOT NULL, 
	reason VARCHAR(20) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (key_hash)
);

CREATE TABLE IF NOT EXISTS leads_contacts (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	name VARCHAR(200), 
	role VARCHAR(200), 
	department VARCHAR(20), 
	email VARCHAR(254), 
	email_badge VARCHAR(15), 
	phone_e164 VARCHAR(20), 
	phone_type VARCHAR(20), 
	phone_badge VARCHAR(15), 
	whatsapp BOOLEAN NOT NULL, 
	dead_reason VARCHAR(200), 
	seen_count INTEGER NOT NULL, 
	last_verified_at TIMESTAMP WITH TIME ZONE, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES leads_companies (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_leads_contacts_phone_e164 ON leads_contacts (phone_e164);

CREATE INDEX IF NOT EXISTS ix_leads_contacts_email ON leads_contacts (email);

CREATE INDEX IF NOT EXISTS ix_leads_contacts_company_id ON leads_contacts (company_id);

CREATE TABLE IF NOT EXISTS leads_evidence (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	task_id INTEGER, 
	source VARCHAR(50) NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	url VARCHAR(1000), 
	snippet TEXT, 
	requirement TEXT, 
	external_key VARCHAR(200) NOT NULL, 
	found_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES leads_companies (id) ON DELETE CASCADE, 
	FOREIGN KEY(task_id) REFERENCES leads_search_tasks (id) ON DELETE SET NULL, 
	UNIQUE (external_key)
);

CREATE INDEX IF NOT EXISTS ix_leads_evidence_company_id ON leads_evidence (company_id);

CREATE TABLE IF NOT EXISTS leads_task_runs (
	id SERIAL NOT NULL, 
	task_id INTEGER NOT NULL, 
	source VARCHAR(50) NOT NULL, 
	started_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	finished_at TIMESTAMP WITH TIME ZONE, 
	status VARCHAR(20) NOT NULL, 
	found INTEGER NOT NULL, 
	new_leads INTEGER NOT NULL, 
	error TEXT, 
	details JSON, 
	PRIMARY KEY (id), 
	FOREIGN KEY(task_id) REFERENCES leads_search_tasks (id) ON DELETE CASCADE
);
-- Added in 0.2.1. For a database created before then:
ALTER TABLE leads_task_runs ADD COLUMN IF NOT EXISTS details JSON;

CREATE INDEX IF NOT EXISTS ix_leads_task_runs_task_id ON leads_task_runs (task_id);

CREATE TABLE IF NOT EXISTS leads_activities (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	contact_id INTEGER, 
	user_id VARCHAR(100), 
	type VARCHAR(20) NOT NULL, 
	body TEXT, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES leads_companies (id) ON DELETE CASCADE, 
	FOREIGN KEY(contact_id) REFERENCES leads_contacts (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_leads_activities_company_id ON leads_activities (company_id);

-- Added in 0.5 (Send to portal, app/leads/portal.py)
CREATE TABLE IF NOT EXISTS leads_portal_sends (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	status VARCHAR(15) NOT NULL, 
	reason VARCHAR(300), 
	record_id INTEGER, 
	tries INTEGER NOT NULL, 
	next_try_at TIMESTAMP WITH TIME ZONE, 
	sent_at TIMESTAMP WITH TIME ZONE, 
	sent_by VARCHAR(100), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (company_id), 
	FOREIGN KEY(company_id) REFERENCES leads_companies (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_leads_portal_sends_status ON leads_portal_sends (status);

CREATE INDEX IF NOT EXISTS ix_leads_portal_sends_next_try_at ON leads_portal_sends (next_try_at);

COMMIT;

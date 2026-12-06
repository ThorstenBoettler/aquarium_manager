CREATE TABLE auth_sessions (
	id INTEGER NOT NULL, 
	sid VARCHAR(64) NOT NULL, 
	created DATETIME NOT NULL, 
	expires DATETIME NOT NULL, 
	last_seen DATETIME NOT NULL, 
	user_agent VARCHAR(200) NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (sid)
);

CREATE TABLE login_failures (
	id INTEGER NOT NULL, 
	client VARCHAR(64) NOT NULL, 
	time DATETIME NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE maintenance_log (
	id INTEGER NOT NULL, 
	task_id INTEGER NOT NULL, 
	time DATETIME NOT NULL, 
	note VARCHAR(200) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(task_id) REFERENCES maintenance_tasks (id) ON DELETE CASCADE
);

CREATE TABLE maintenance_tasks (
	id INTEGER NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	interval_days INTEGER NOT NULL, 
	note VARCHAR(200) NOT NULL, 
	enabled BOOLEAN NOT NULL, 
	notified_due INTEGER, 
	pre_alert_days INTEGER, 
	notified_pre INTEGER, 
	PRIMARY KEY (id)
);

CREATE TABLE pump_profiles (
	id INTEGER NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	enabled BOOLEAN NOT NULL, 
	days VARCHAR(20) NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE pump_steps (
	id INTEGER NOT NULL, 
	profile_id INTEGER NOT NULL, 
	time VARCHAR(5) NOT NULL, 
	percent INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(profile_id) REFERENCES pump_profiles (id) ON DELETE CASCADE
);

CREATE TABLE push_subscriptions (
	id INTEGER NOT NULL, 
	endpoint VARCHAR(600) NOT NULL, 
	p256dh VARCHAR(200) NOT NULL, 
	auth VARCHAR(100) NOT NULL, 
	user_agent VARCHAR(200) NOT NULL, 
	created DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (endpoint)
);

CREATE TABLE schedule_slots (
	id INTEGER NOT NULL, 
	schedule_id INTEGER NOT NULL, 
	start VARCHAR(5) NOT NULL, 
	"end" VARCHAR(5) NOT NULL, 
	start_mode VARCHAR(10) DEFAULT 'fixed' NOT NULL, 
	start_offset INTEGER DEFAULT '0' NOT NULL, 
	end_mode VARCHAR(10) DEFAULT 'fixed' NOT NULL, 
	end_offset INTEGER DEFAULT '0' NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(schedule_id) REFERENCES schedules (id) ON DELETE CASCADE
);

CREATE TABLE schedules (
	id INTEGER NOT NULL, 
	device_key VARCHAR(50) NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	enabled BOOLEAN NOT NULL, 
	days VARCHAR(20) NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE settings (
	"key" VARCHAR(50) NOT NULL, 
	value VARCHAR(200) NOT NULL, 
	PRIMARY KEY ("key")
);

CREATE TABLE water_changes (
	id INTEGER NOT NULL, 
	time DATETIME NOT NULL, 
	liters DOUBLE, 
	percent DOUBLE, 
	note VARCHAR(200) NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE water_parameters (
	id INTEGER NOT NULL, 
	"key" VARCHAR(40) NOT NULL, 
	name VARCHAR(60) NOT NULL, 
	unit VARCHAR(20) NOT NULL, 
	decimals INTEGER NOT NULL, 
	target_value DOUBLE, 
	target_min DOUBLE, 
	target_max DOUBLE, 
	interval_days INTEGER, 
	enabled BOOLEAN NOT NULL, 
	sort INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE ("key")
);

CREATE INDEX ix_login_failures_client ON login_failures (client);

CREATE INDEX ix_login_failures_time ON login_failures (time);


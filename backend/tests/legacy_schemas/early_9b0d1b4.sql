CREATE TABLE schedule_slots (
	id INTEGER NOT NULL, 
	schedule_id INTEGER NOT NULL, 
	start VARCHAR(5) NOT NULL, 
	"end" VARCHAR(5) NOT NULL, 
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
	target_min DOUBLE, 
	target_max DOUBLE, 
	interval_days INTEGER, 
	enabled BOOLEAN NOT NULL, 
	sort INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE ("key")
);


CREATE TABLE emberbound_save_version (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    revision INTEGER NOT NULL CHECK (revision >= 0),
    nonce TEXT NOT NULL
);

INSERT INTO emberbound_save_version VALUES (1, 0, '');

CREATE TABLE emberbound_save_chunk (
    position INTEGER PRIMARY KEY CHECK (position >= 0),
    data TEXT NOT NULL CHECK (length(data) BETWEEN 1 AND 120000)
);

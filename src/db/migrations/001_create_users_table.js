const up = async (db) => {
  await db.run(`
    CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      username TEXT NOT NULL UNIQUE,
      email TEXT NOT NULL UNIQUE,
      password_hash TEXT NOT NULL,
      created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
      updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
  `);

  await db.run(`
    CREATE INDEX idx_users_username ON users(username);
  `);

  await db.run(`
    CREATE INDEX idx_users_email ON users(email);
  `);
};

const down = async (db) => {
  await db.run('DROP TABLE IF EXISTS users');
};

module.exports = { up, down };

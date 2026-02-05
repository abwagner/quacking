const up = async (db) => {
  await db.run(`
    CREATE TABLE IF NOT EXISTS migrations (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      filename TEXT NOT NULL UNIQUE,
      executed_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
  `);
};

const down = async (db) => {
  await db.run('DROP TABLE IF EXISTS migrations');
};

module.exports = { up, down };

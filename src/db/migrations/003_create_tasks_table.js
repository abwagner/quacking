const up = async (db) => {
  await db.run(`
    CREATE TABLE IF NOT EXISTS tasks (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      title TEXT NOT NULL,
      description TEXT,
      status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'in_progress', 'completed')),
      priority TEXT NOT NULL DEFAULT 'medium' CHECK(priority IN ('low', 'medium', 'high')),
      project_id INTEGER NOT NULL,
      assignee_id INTEGER,
      created_by INTEGER NOT NULL,
      due_date DATETIME,
      completed_at DATETIME,
      created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
      updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
      FOREIGN KEY (assignee_id) REFERENCES users(id) ON DELETE SET NULL,
      FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE CASCADE
    )
  `);

  await db.run(`
    CREATE INDEX idx_tasks_project_id ON tasks(project_id);
  `);

  await db.run(`
    CREATE INDEX idx_tasks_assignee_id ON tasks(assignee_id);
  `);

  await db.run(`
    CREATE INDEX idx_tasks_status ON tasks(status);
  `);

  await db.run(`
    CREATE INDEX idx_tasks_priority ON tasks(priority);
  `);
};

const down = async (db) => {
  await db.run('DROP TABLE IF EXISTS tasks');
};

module.exports = { up, down };

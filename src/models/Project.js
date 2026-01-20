const database = require('../db/database');

class Project {
  constructor(data) {
    this.id = data.id;
    this.name = data.name;
    this.description = data.description;
    this.owner_id = data.owner_id;
    this.created_at = data.created_at;
    this.updated_at = data.updated_at;
  }

  static async create({ name, description, owner_id }) {
    const result = await database.run(
      'INSERT INTO projects (name, description, owner_id) VALUES (?, ?, ?)',
      [name, description, owner_id]
    );
    
    // Add owner as admin member
    await database.run(
      'INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, ?)',
      [result.lastID, owner_id, 'admin']
    );
    
    return Project.findById(result.lastID);
  }

  static async findById(id) {
    const row = await database.get(
      'SELECT * FROM projects WHERE id = ?',
      [id]
    );
    
    return row ? new Project(row) : null;
  }

  static async findByOwner(owner_id) {
    const rows = await database.all(
      'SELECT * FROM projects WHERE owner_id = ? ORDER BY created_at DESC',
      [owner_id]
    );
    
    return rows.map(row => new Project(row));
  }

  static async findByMember(user_id) {
    const rows = await database.all(`
      SELECT p.* FROM projects p
      JOIN project_members pm ON p.id = pm.project_id
      WHERE pm.user_id = ?
      ORDER BY p.created_at DESC
    `, [user_id]);
    
    return rows.map(row => new Project(row));
  }

  async update(data) {
    const fields = [];
    const values = [];
    
    if (data.name !== undefined) {
      fields.push('name = ?');
      values.push(data.name);
    }
    
    if (data.description !== undefined) {
      fields.push('description = ?');
      values.push(data.description);
    }
    
    if (fields.length === 0) return this;
    
    fields.push('updated_at = CURRENT_TIMESTAMP');
    values.push(this.id);
    
    await database.run(
      `UPDATE projects SET ${fields.join(', ')} WHERE id = ?`,
      values
    );
    
    return Project.findById(this.id);
  }

  async delete() {
    await database.run('DELETE FROM projects WHERE id = ?', [this.id]);
  }

  async addMember(user_id, role = 'member') {
    await database.run(
      'INSERT OR REPLACE INTO project_members (project_id, user_id, role) VALUES (?, ?, ?)',
      [this.id, user_id, role]
    );
  }

  async removeMember(user_id) {
    await database.run(
      'DELETE FROM project_members WHERE project_id = ? AND user_id = ?',
      [this.id, user_id]
    );
  }

  async getMembers() {
    const rows = await database.all(`
      SELECT u.*, pm.role, pm.joined_at
      FROM users u
      JOIN project_members pm ON u.id = pm.user_id
      WHERE pm.project_id = ?
      ORDER BY pm.joined_at
    `, [this.id]);
    
    return rows.map(row => ({
      id: row.id,
      username: row.username,
      email: row.email,
      role: row.role,
      joined_at: row.joined_at
    }));
  }

  async getMemberRole(user_id) {
    const row = await database.get(
      'SELECT role FROM project_members WHERE project_id = ? AND user_id = ?',
      [this.id, user_id]
    );
    
    return row ? row.role : null;
  }

  async isMember(user_id) {
    const role = await this.getMemberRole(user_id);
    return role !== null;
  }

  async isAdmin(user_id) {
    const role = await this.getMemberRole(user_id);
    return role === 'admin' || this.owner_id === user_id;
  }

  async getTasks() {
    const Task = require('./Task');
    return Task.findByProject(this.id);
  }
}

module.exports = Project;
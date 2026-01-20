const database = require('../db/database');

class Task {
  constructor(data) {
    this.id = data.id;
    this.title = data.title;
    this.description = data.description;
    this.status = data.status;
    this.priority = data.priority;
    this.project_id = data.project_id;
    this.assignee_id = data.assignee_id;
    this.created_by = data.created_by;
    this.due_date = data.due_date;
    this.completed_at = data.completed_at;
    this.created_at = data.created_at;
    this.updated_at = data.updated_at;
  }

  static async create(data) {
    const {
      title,
      description,
      status = 'pending',
      priority = 'medium',
      project_id,
      assignee_id,
      created_by,
      due_date
    } = data;
    
    const result = await database.run(
      `INSERT INTO tasks (title, description, status, priority, project_id, assignee_id, created_by, due_date)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
      [title, description, status, priority, project_id, assignee_id, created_by, due_date]
    );
    
    return Task.findById(result.lastID);
  }

  static async findById(id) {
    const row = await database.get(
      'SELECT * FROM tasks WHERE id = ?',
      [id]
    );
    
    return row ? new Task(row) : null;
  }

  static async findByProject(project_id) {
    const rows = await database.all(
      'SELECT * FROM tasks WHERE project_id = ? ORDER BY created_at DESC',
      [project_id]
    );
    
    return rows.map(row => new Task(row));
  }

  static async findByAssignee(assignee_id) {
    const rows = await database.all(
      'SELECT * FROM tasks WHERE assignee_id = ? ORDER BY due_date ASC NULLS LAST, priority DESC',
      [assignee_id]
    );
    
    return rows.map(row => new Task(row));
  }

  static async findByProjectAndFilters(project_id, filters = {}) {
    let query = 'SELECT * FROM tasks WHERE project_id = ?';
    const params = [project_id];
    
    if (filters.status) {
      query += ' AND status = ?';
      params.push(filters.status);
    }
    
    if (filters.priority) {
      query += ' AND priority = ?';
      params.push(filters.priority);
    }
    
    if (filters.assignee_id) {
      query += ' AND assignee_id = ?';
      params.push(filters.assignee_id);
    }
    
    query += ' ORDER BY created_at DESC';
    
    const rows = await database.all(query, params);
    return rows.map(row => new Task(row));
  }

  async update(data) {
    const fields = [];
    const values = [];
    
    const updateableFields = [
      'title', 'description', 'status', 'priority',
      'assignee_id', 'due_date'
    ];
    
    for (const field of updateableFields) {
      if (data[field] !== undefined) {
        fields.push(`${field} = ?`);
        values.push(data[field]);
      }
    }
    
    // Handle status change to completed
    if (data.status === 'completed' && this.status !== 'completed') {
      fields.push('completed_at = CURRENT_TIMESTAMP');
    } else if (data.status !== 'completed' && this.status === 'completed') {
      fields.push('completed_at = NULL');
    }
    
    if (fields.length === 0) return this;
    
    fields.push('updated_at = CURRENT_TIMESTAMP');
    values.push(this.id);
    
    await database.run(
      `UPDATE tasks SET ${fields.join(', ')} WHERE id = ?`,
      values
    );
    
    return Task.findById(this.id);
  }

  async delete() {
    await database.run('DELETE FROM tasks WHERE id = ?', [this.id]);
  }

  async getProject() {
    const Project = require('./Project');
    return Project.findById(this.project_id);
  }

  async getAssignee() {
    if (!this.assignee_id) return null;
    const User = require('./User');
    return User.findById(this.assignee_id);
  }

  async getCreator() {
    const User = require('./User');
    return User.findById(this.created_by);
  }
}

module.exports = Task;
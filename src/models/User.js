const bcrypt = require('bcrypt');
const database = require('../db/database');

class User {
  constructor(data) {
    this.id = data.id;
    this.username = data.username;
    this.email = data.email;
    this.password_hash = data.password_hash;
    this.created_at = data.created_at;
    this.updated_at = data.updated_at;
  }

  static async create({ username, email, password }) {
    const passwordHash = await bcrypt.hash(password, 10);
    
    const result = await database.run(
      'INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)',
      [username, email, passwordHash]
    );
    
    return User.findById(result.lastID);
  }

  static async findById(id) {
    const row = await database.get(
      'SELECT * FROM users WHERE id = ?',
      [id]
    );
    
    return row ? new User(row) : null;
  }

  static async findByUsername(username) {
    const row = await database.get(
      'SELECT * FROM users WHERE username = ?',
      [username]
    );
    
    return row ? new User(row) : null;
  }

  static async findByEmail(email) {
    const row = await database.get(
      'SELECT * FROM users WHERE email = ?',
      [email]
    );
    
    return row ? new User(row) : null;
  }

  async verifyPassword(password) {
    return bcrypt.compare(password, this.password_hash);
  }

  async update(data) {
    const fields = [];
    const values = [];
    
    if (data.username) {
      fields.push('username = ?');
      values.push(data.username);
    }
    
    if (data.email) {
      fields.push('email = ?');
      values.push(data.email);
    }
    
    if (data.password) {
      fields.push('password_hash = ?');
      values.push(await bcrypt.hash(data.password, 10));
    }
    
    if (fields.length === 0) return this;
    
    fields.push('updated_at = CURRENT_TIMESTAMP');
    values.push(this.id);
    
    await database.run(
      `UPDATE users SET ${fields.join(', ')} WHERE id = ?`,
      values
    );
    
    return User.findById(this.id);
  }

  async delete() {
    await database.run('DELETE FROM users WHERE id = ?', [this.id]);
  }

  toJSON() {
    const { password_hash, ...user } = this;
    return user;
  }
}

module.exports = User;
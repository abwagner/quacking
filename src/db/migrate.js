const fs = require('fs').promises;
const path = require('path');
const database = require('./database');

const MIGRATIONS_DIR = path.join(__dirname, 'migrations');

class Migrator {
  async run() {
    try {
      await database.connect();
      
      // Create migrations table if it doesn't exist
      await this.createMigrationsTable();
      
      // Get list of migrations
      const files = await fs.readdir(MIGRATIONS_DIR);
      const migrationFiles = files.filter(f => f.endsWith('.js')).sort();
      
      // Get executed migrations
      const executed = await database.all('SELECT filename FROM migrations');
      const executedSet = new Set(executed.map(m => m.filename));
      
      // Run pending migrations
      for (const file of migrationFiles) {
        if (!executedSet.has(file)) {
          console.log(`Running migration: ${file}`);
          const migration = require(path.join(MIGRATIONS_DIR, file));
          
          await migration.up(database);
          await database.run('INSERT INTO migrations (filename) VALUES (?)', [file]);
          console.log(`Completed migration: ${file}`);
        }
      }
      
      console.log('All migrations completed successfully');
    } catch (error) {
      console.error('Migration error:', error);
      process.exit(1);
    } finally {
      await database.close();
    }
  }
  
  async rollback() {
    try {
      await database.connect();
      
      // Get last executed migration
      const lastMigration = await database.get(
        'SELECT filename FROM migrations ORDER BY id DESC LIMIT 1'
      );
      
      if (!lastMigration) {
        console.log('No migrations to rollback');
        return;
      }
      
      console.log(`Rolling back migration: ${lastMigration.filename}`);
      const migration = require(path.join(MIGRATIONS_DIR, lastMigration.filename));
      
      await migration.down(database);
      await database.run('DELETE FROM migrations WHERE filename = ?', [lastMigration.filename]);
      console.log(`Rollback completed: ${lastMigration.filename}`);
    } catch (error) {
      console.error('Rollback error:', error);
      process.exit(1);
    } finally {
      await database.close();
    }
  }
  
  async createMigrationsTable() {
    // Check if migrations table exists
    const tableExists = await database.get(
      "SELECT name FROM sqlite_master WHERE type='table' AND name='migrations'"
    );
    
    if (!tableExists) {
      // Run the migrations table migration manually
      const migration = require(path.join(MIGRATIONS_DIR, '005_create_migrations_table.js'));
      await migration.up(database);
    }
  }
}

const migrator = new Migrator();

if (process.argv[2] === 'rollback') {
  migrator.rollback();
} else {
  migrator.run();
}
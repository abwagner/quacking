#!/usr/bin/env bash
# setup_github_project.sh - Automate GitHub Projects setup for VDD integration
#
# Prerequisites:
#   - GitHub CLI (gh) installed and authenticated
#   - Repository with Projects (V2) enabled
#
# Usage:
#   ./setup_github_project.sh <owner> <repo>
#
# Example:
#   ./setup_github_project.sh myorg my-project

set -e

# Check for required arguments
if [ $# -lt 2 ]; then
    echo "Usage: $0 <owner> <repo>"
    echo "Example: $0 myorg my-project"
    exit 1
fi

OWNER="$1"
REPO="$2"
REPO_FULL="$OWNER/$REPO"

echo "Setting up GitHub Projects for VDD integration"
echo "Repository: $REPO_FULL"
echo ""

# Check if gh CLI is installed
if ! command -v gh &> /dev/null; then
    echo "Error: GitHub CLI (gh) is not installed."
    echo "Install with: brew install gh (macOS) or see https://cli.github.com/"
    exit 1
fi

# Check if authenticated
if ! gh auth status &> /dev/null; then
    echo "Error: Not authenticated with GitHub CLI."
    echo "Run: gh auth login"
    exit 1
fi

# ============================================================================
# Step 1: Create Labels
# ============================================================================

echo "Step 1: Creating VDD labels..."

# Core labels
LABELS=(
    "vdd-finding:Finding from VDD adversary review:#d73a4a"
    "vdd-spec-change:Proposed specification change:#0075ca"
    "vdd-step:VDD build step tracking:#5319e7"
    "vdd-blocking:Blocks build progress:#b60205"
    "vdd-resolved:Issue resolved:#0e8a16"
)

# Category labels
CATEGORIES=(
    "vdd-category:spec_violation:#fbca04"
    "vdd-category:logic_gap:#fef2c0"
    "vdd-category:security_issue:#d93f0b"
    "vdd-category:test_gap:#1d76db"
    "vdd-category:edge_case:#bfd4f2"
    "vdd-category:best_practice:#c5def5"
)

# Severity labels
SEVERITIES=(
    "vdd-severity:critical:#b60205"
    "vdd-severity:high:#d73a4a"
    "vdd-severity:medium:#e99695"
    "vdd-severity:low:#f9d0c4"
)

# Create all labels
for label_spec in "${LABELS[@]}" "${CATEGORIES[@]}" "${SEVERITIES[@]}"; do
    IFS=':' read -r name desc color <<< "$label_spec"
    echo "  Creating label: $name"
    gh label create "$name" --description "$desc" --color "${color#\#}" --repo "$REPO_FULL" 2>/dev/null || \
        echo "    (already exists or error)"
done

echo "Labels created."
echo ""

# ============================================================================
# Step 2: Create GitHub Project (V2)
# ============================================================================

echo "Step 2: Creating GitHub Project..."

PROJECT_TITLE="VDD Build Tracking"

# Check if project already exists
EXISTING_PROJECT=$(gh project list --owner "$OWNER" --format json 2>/dev/null | \
    jq -r ".projects[] | select(.title==\"$PROJECT_TITLE\") | .number" 2>/dev/null || echo "")

if [ -n "$EXISTING_PROJECT" ]; then
    echo "  Project '$PROJECT_TITLE' already exists (number: $EXISTING_PROJECT)"
    PROJECT_NUMBER="$EXISTING_PROJECT"
else
    echo "  Creating new project: $PROJECT_TITLE"
    PROJECT_URL=$(gh project create --owner "$OWNER" --title "$PROJECT_TITLE" --format json | jq -r '.url')
    PROJECT_NUMBER=$(echo "$PROJECT_URL" | grep -oE '[0-9]+$')
    echo "  Created project number: $PROJECT_NUMBER"
fi

echo ""

# ============================================================================
# Step 3: Configure Custom Fields
# ============================================================================

echo "Step 3: Configuring custom fields..."

# Note: Custom field creation via CLI is limited. The user will need to
# create these manually or we can use the GraphQL API.

echo "  Custom fields must be created manually in the GitHub UI or via GraphQL API."
echo ""
echo "  Required fields:"
echo "    1. 'Severity' (single-select): critical, high, medium, low"
echo "    2. 'Category' (single-select): spec_violation, logic_gap, security_issue, test_gap, edge_case, best_practice"
echo "    3. 'Step ID' (text): VDD step identifier"
echo ""
echo "  To create via GraphQL, run: ./setup_github_fields.py --project $PROJECT_NUMBER"
echo ""

# ============================================================================
# Step 4: Generate configuration snippet
# ============================================================================

echo "Step 4: Configuration snippet for vdd.toml"
echo ""
echo "Add the following to your vdd.toml (update field IDs after creating custom fields):"
echo ""
echo "---"
cat << EOF
[github]
enabled = true
owner = "$OWNER"
repo = "$REPO"
project_number = $PROJECT_NUMBER
token_env_var = "GITHUB_TOKEN"

[github.field_ids]
# Get these IDs from the GraphQL API after creating custom fields
# Use: ./scripts/get_field_ids.py --project $PROJECT_NUMBER
severity = "PVTSSF_..."
category = "PVTSSF_..."
step_id = "PVTF_..."
EOF
echo "---"
echo ""

# ============================================================================
# Summary
# ============================================================================

echo "Setup complete!"
echo ""
echo "Next steps:"
echo "  1. Create custom fields in GitHub Project UI or via ./scripts/setup_github_fields.py"
echo "  2. Get field IDs with: ./scripts/get_field_ids.py --project $PROJECT_NUMBER"
echo "  3. Update your vdd.toml with the field IDs"
echo "  4. Set GITHUB_TOKEN environment variable with a fine-grained PAT"
echo ""

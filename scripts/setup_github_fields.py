#!/usr/bin/env python3
"""
setup_github_fields.py - Create custom fields for VDD GitHub Projects integration.

This script uses the GitHub GraphQL API to create the required custom fields
for the VDD integration in a GitHub Project (V2).

Prerequisites:
    - GITHUB_TOKEN environment variable set with a PAT that has project write access
    - Python 3.11+
    - GitHub Project (V2) already created

Usage:
    python setup_github_fields.py --owner <owner> --project <number>

Example:
    python setup_github_fields.py --owner myorg --project 1
"""

import argparse
import json
import os
import sys
from urllib.request import Request, urlopen
from urllib.error import HTTPError


GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"


# VDD field definitions
VDD_FIELDS = {
    "severity": {
        "name": "Severity",
        "type": "SINGLE_SELECT",
        "options": ["critical", "high", "medium", "low"],
    },
    "category": {
        "name": "Category",
        "type": "SINGLE_SELECT",
        "options": [
            "spec_violation",
            "logic_gap",
            "security_issue",
            "test_gap",
            "edge_case",
            "best_practice",
        ],
    },
    "step_id": {
        "name": "Step ID",
        "type": "TEXT",
        "options": None,
    },
}


def graphql_query(query: str, variables: dict, token: str) -> dict:
    """Execute a GraphQL query against GitHub API."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    data = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    request = Request(GITHUB_GRAPHQL_URL, data=data, headers=headers, method="POST")

    try:
        with urlopen(request) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as e:
        error_body = e.read().decode("utf-8")
        print(f"GraphQL Error: {e.code}")
        print(error_body)
        sys.exit(1)


def get_project_id(owner: str, project_number: int, token: str) -> str:
    """Get the node ID of a GitHub Project (V2)."""
    query = """
    query($owner: String!, $number: Int!) {
      user(login: $owner) {
        projectV2(number: $number) {
          id
        }
      }
      organization(login: $owner) {
        projectV2(number: $number) {
          id
        }
      }
    }
    """

    result = graphql_query(query, {"owner": owner, "number": project_number}, token)

    if "errors" in result:
        print("GraphQL Errors:")
        for error in result["errors"]:
            print(f"  - {error.get('message', 'Unknown error')}")
        sys.exit(1)

    data = result.get("data", {})

    if data.get("user") and data["user"].get("projectV2"):
        return data["user"]["projectV2"]["id"]
    elif data.get("organization") and data["organization"].get("projectV2"):
        return data["organization"]["projectV2"]["id"]

    print(f"Error: Could not find project {project_number} for owner '{owner}'")
    sys.exit(1)


def get_existing_fields(project_id: str, token: str) -> dict:
    """Get existing fields in the project."""
    query = """
    query($projectId: ID!) {
      node(id: $projectId) {
        ... on ProjectV2 {
          fields(first: 50) {
            nodes {
              ... on ProjectV2Field {
                id
                name
              }
              ... on ProjectV2SingleSelectField {
                id
                name
              }
            }
          }
        }
      }
    }
    """

    result = graphql_query(query, {"projectId": project_id}, token)
    fields = result.get("data", {}).get("node", {}).get("fields", {}).get("nodes", [])

    return {f.get("name", "").lower(): f.get("id") for f in fields if f}


def create_single_select_field(
    project_id: str, name: str, options: list[str], token: str
) -> str:
    """Create a single-select field in the project."""
    # First create the field
    mutation = """
    mutation($projectId: ID!, $name: String!, $dataType: ProjectV2CustomFieldType!) {
      createProjectV2Field(input: {
        projectId: $projectId
        name: $name
        dataType: $dataType
      }) {
        projectV2Field {
          ... on ProjectV2SingleSelectField {
            id
            name
          }
        }
      }
    }
    """

    variables = {
        "projectId": project_id,
        "name": name,
        "dataType": "SINGLE_SELECT",
    }

    result = graphql_query(mutation, variables, token)

    if "errors" in result:
        # Field might already exist
        for error in result["errors"]:
            if "already exists" in error.get("message", "").lower():
                print(f"    Field '{name}' already exists, skipping creation")
                return None
        print(f"Error creating field '{name}':")
        for error in result["errors"]:
            print(f"  - {error.get('message', 'Unknown error')}")
        return None

    field_data = result.get("data", {}).get("createProjectV2Field", {}).get("projectV2Field", {})
    field_id = field_data.get("id")

    if not field_id:
        print(f"Warning: Could not get field ID for '{name}'")
        return None

    # Note: Adding options to single-select fields requires the updateProjectV2ItemFieldValue mutation
    # which is more complex. For now, users need to add options manually.
    print(f"    Created field '{name}' (ID: {field_id})")
    print(f"    Note: Add options manually in the GitHub UI: {', '.join(options)}")

    return field_id


def create_text_field(project_id: str, name: str, token: str) -> str:
    """Create a text field in the project."""
    mutation = """
    mutation($projectId: ID!, $name: String!, $dataType: ProjectV2CustomFieldType!) {
      createProjectV2Field(input: {
        projectId: $projectId
        name: $name
        dataType: $dataType
      }) {
        projectV2Field {
          ... on ProjectV2Field {
            id
            name
          }
        }
      }
    }
    """

    variables = {
        "projectId": project_id,
        "name": name,
        "dataType": "TEXT",
    }

    result = graphql_query(mutation, variables, token)

    if "errors" in result:
        for error in result["errors"]:
            if "already exists" in error.get("message", "").lower():
                print(f"    Field '{name}' already exists, skipping creation")
                return None
        print(f"Error creating field '{name}':")
        for error in result["errors"]:
            print(f"  - {error.get('message', 'Unknown error')}")
        return None

    field_data = result.get("data", {}).get("createProjectV2Field", {}).get("projectV2Field", {})
    field_id = field_data.get("id")

    print(f"    Created field '{name}' (ID: {field_id})")
    return field_id


def main():
    parser = argparse.ArgumentParser(
        description="Create custom fields for VDD GitHub Projects integration"
    )
    parser.add_argument("--owner", required=True, help="GitHub user or organization")
    parser.add_argument("--project", type=int, required=True, help="Project number")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be created")

    args = parser.parse_args()

    # Get token from environment
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("Error: GITHUB_TOKEN environment variable not set")
        print("Create a fine-grained PAT with project write access and set:")
        print("  export GITHUB_TOKEN=ghp_...")
        sys.exit(1)

    print(f"Setting up VDD fields for project {args.project} (owner: {args.owner})")
    print("")

    if args.dry_run:
        print("DRY RUN - No changes will be made")
        print("")
        print("Fields that would be created:")
        for key, config in VDD_FIELDS.items():
            print(f"  - {config['name']} ({config['type']})")
            if config["options"]:
                print(f"    Options: {', '.join(config['options'])}")
        print("")
        print("Remove --dry-run to create fields")
        return

    # Get project ID
    print("Getting project ID...")
    project_id = get_project_id(args.owner, args.project, token)
    print(f"  Project ID: {project_id}")
    print("")

    # Check existing fields
    print("Checking existing fields...")
    existing = get_existing_fields(project_id, token)
    print(f"  Found {len(existing)} existing fields")
    print("")

    # Create VDD fields
    print("Creating VDD fields...")
    created_fields = {}

    for key, config in VDD_FIELDS.items():
        name = config["name"]
        if name.lower() in existing:
            print(f"  Skipping '{name}' - already exists")
            created_fields[key] = existing[name.lower()]
            continue

        print(f"  Creating '{name}'...")
        if config["type"] == "SINGLE_SELECT":
            field_id = create_single_select_field(
                project_id, name, config["options"], token
            )
        else:
            field_id = create_text_field(project_id, name, token)

        if field_id:
            created_fields[key] = field_id

    print("")
    print("Done!")
    print("")
    print("To get the full configuration, run:")
    print(f"  python scripts/get_field_ids.py --owner {args.owner} --project {args.project} --format toml")


if __name__ == "__main__":
    main()

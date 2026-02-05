#!/usr/bin/env python3
"""
get_field_ids.py - Retrieve GitHub Project field IDs for VDD configuration.

This script queries the GitHub GraphQL API to get the field IDs needed
for the VDD GitHub Projects integration configuration.

Prerequisites:
    - GITHUB_TOKEN environment variable set with a PAT that has project access
    - Python 3.11+

Usage:
    python get_field_ids.py --owner <owner> --project <number>

Example:
    python get_field_ids.py --owner myorg --project 1
"""

import argparse
import json
import os
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"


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


def get_project_fields(owner: str, project_number: int, token: str) -> dict:
    """Get all fields for a GitHub Project (V2)."""
    query = """
    query($owner: String!, $number: Int!) {
      user(login: $owner) {
        projectV2(number: $number) {
          id
          title
          fields(first: 50) {
            nodes {
              ... on ProjectV2Field {
                id
                name
                dataType
              }
              ... on ProjectV2SingleSelectField {
                id
                name
                dataType
                options {
                  id
                  name
                }
              }
              ... on ProjectV2IterationField {
                id
                name
                dataType
              }
            }
          }
        }
      }
      organization(login: $owner) {
        projectV2(number: $number) {
          id
          title
          fields(first: 50) {
            nodes {
              ... on ProjectV2Field {
                id
                name
                dataType
              }
              ... on ProjectV2SingleSelectField {
                id
                name
                dataType
                options {
                  id
                  name
                }
              }
              ... on ProjectV2IterationField {
                id
                name
                dataType
              }
            }
          }
        }
      }
    }
    """

    variables = {"owner": owner, "number": project_number}
    result = graphql_query(query, variables, token)

    # Check for errors
    if "errors" in result:
        print("GraphQL Errors:")
        for error in result["errors"]:
            print(f"  - {error.get('message', 'Unknown error')}")
        sys.exit(1)

    # Try user first, then organization
    data = result.get("data", {})
    project = None

    if data.get("user") and data["user"].get("projectV2"):
        project = data["user"]["projectV2"]
    elif data.get("organization") and data["organization"].get("projectV2"):
        project = data["organization"]["projectV2"]

    if not project:
        print(f"Error: Could not find project {project_number} for owner '{owner}'")
        print("Make sure the project exists and your token has access to it.")
        sys.exit(1)

    return project


def main():
    parser = argparse.ArgumentParser(
        description="Get GitHub Project field IDs for VDD configuration"
    )
    parser.add_argument("--owner", required=True, help="GitHub user or organization")
    parser.add_argument("--project", type=int, required=True, help="Project number")
    parser.add_argument(
        "--format",
        choices=["table", "toml", "json"],
        default="table",
        help="Output format (default: table)",
    )

    args = parser.parse_args()

    # Get token from environment
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("Error: GITHUB_TOKEN environment variable not set")
        print("Create a fine-grained PAT with project access and set:")
        print("  export GITHUB_TOKEN=ghp_...")
        sys.exit(1)

    # Get project fields
    project = get_project_fields(args.owner, args.project, token)
    fields = project.get("fields", {}).get("nodes", [])

    # Identify VDD-relevant fields
    vdd_fields = {
        "severity": None,
        "category": None,
        "step_id": None,
    }

    for field in fields:
        if not field:
            continue
        name = field.get("name", "").lower()
        if "severity" in name:
            vdd_fields["severity"] = field
        elif "category" in name:
            vdd_fields["category"] = field
        elif "step" in name and "id" in name:
            vdd_fields["step_id"] = field

    # Output based on format
    if args.format == "json":
        print(
            json.dumps(
                {
                    "project_id": project.get("id"),
                    "project_title": project.get("title"),
                    "fields": fields,
                    "vdd_fields": {k: v for k, v in vdd_fields.items() if v},
                },
                indent=2,
            )
        )

    elif args.format == "toml":
        print(f"# GitHub Projects Configuration for: {project.get('title')}")
        print(f"# Project ID: {project.get('id')}")
        print("")
        print("[github.field_ids]")
        for key, field in vdd_fields.items():
            if field:
                print(f'{key} = "{field.get("id")}"')
            else:
                print(f'# {key} = "FIELD_NOT_FOUND"  # Create this field in the project')

    else:  # table format
        print(f"\nProject: {project.get('title')}")
        print(f"Project ID: {project.get('id')}")
        print("")
        print("All Fields:")
        print("-" * 70)
        print(f"{'Name':<25} {'Type':<20} {'ID'}")
        print("-" * 70)

        for field in fields:
            if not field:
                continue
            name = field.get("name", "")
            data_type = field.get("dataType", "")
            field_id = field.get("id", "")
            print(f"{name:<25} {data_type:<20} {field_id}")

            # Show options for single-select fields
            if "options" in field:
                for opt in field["options"]:
                    print(f"  └── {opt.get('name')}: {opt.get('id')}")

        print("")
        print("VDD Configuration Fields:")
        print("-" * 70)
        for key, field in vdd_fields.items():
            if field:
                print(f"  {key}: {field.get('id')} ({field.get('name')})")
            else:
                print(f"  {key}: NOT FOUND - create this field in the project")

        print("")
        print("To get TOML config snippet, run:")
        print(f"  python {sys.argv[0]} --owner {args.owner} --project {args.project} --format toml")


if __name__ == "__main__":
    main()

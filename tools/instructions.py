"""Server instructions: the index a client loads when it connects.

Claude Code loads these at session start next to the tool names (descriptions
load on demand) and truncates them at 4096 characters, so keep this short:
what the tools are for, how they relate, and the rules every workflow shares.
Do not repeat the tool descriptions here.
"""

SERVER_INSTRUCTIONS = """\
Tools for a Revit model that is open right now on a Windows PC (Revit in \
Brazilian Portuguese, through pyRevit). Use them for anything about the \
open Revit project: reading it, modeling, documentation, checks, \
quantities and export.

Start with get_revit_status, then get_revit_model_info. Names of views, \
levels, categories, parameters and phases come back in Portuguese \
("Nível 1", "Paredes", "Comentários", "Construção nova"); reuse them as \
returned. Lengths and coordinates are meters; areas are m².

Read before you write: get_revit_model_info (include levels for ids), \
list_revit_views, list_families, \
get_selected_elements, get_element_parameters and \
list_category_parameters give the real ids, names and types. Never guess \
ids or type names. List tools take filters and a limit; do not ask for \
the whole model.

Writing: every batch write tool defaults to dry_run=true. Always run the \
preview first and show it to the user, then call again with dry_run=false; \
do this even when the user says to go ahead directly (the preview is cheap \
and catches wrong names, levels and types before Revit asks for approval). The real run opens an \
approval dialog in Revit that someone at the PC must accept; a call that \
seems stuck is usually waiting there. A refusal (403) is final: do not \
retry or work around it. Each write is all or nothing and one Ctrl+Z.

Common workflows:
- Plan: create_walls -> create_rooms -> place_hosted_families (doors, \
windows) -> create_floors_ceilings_from_rooms (kind floor, then ceiling).
- Documentation: create_sheets -> place_views_on_sheets -> \
apply_view_template -> tag_elements -> renumber_elements.
- Parameters: bulk_set_parameters, or import_parameters_from_csv for a \
spreadsheet.
- Before issuing: model_health_report, check_sheets, audit_template, \
check_render_materials, then export_sheets_pdf.
- Quantities: room_finishes, quantities_by_rule, export_rooms, \
export_schedule.
- Renovation: phases_report, then set_element_phases.

Doors, windows, tags and title blocks need the family loaded in the \
project; if a tool reports it missing, ask the user to load it. \
execute_revit_code is the last resort: prefer a specific tool, and tell \
the user what the code does. After writing, confirm the result by reading \
it back instead of assuming it worked.
"""

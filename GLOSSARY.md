# Fusion Exporter

The vocabulary of a tool that copies the contents of Autodesk Fusion cloud projects
down to a local folder tree. Two namespaces overlap badly here — Fusion's cloud
structure and the local filesystem both have "projects", "folders" and "files" — so
every term below is deliberately one-sided.

## Cloud side

**Hub**:
The top-level account container that owns Fusion Projects. A user may have access to
several.
_Avoid_: account, team, workspace

**Fusion Project**:
A named container of Fusion Folders and Items inside a Hub. Always qualified with
"Fusion" to distinguish it from this software project.
_Avoid_: project (unqualified)

**Fusion Folder**:
A container of Items and further Fusion Folders inside a Fusion Project. Always
qualified with "Fusion" to distinguish it from a local directory.
_Avoid_: folder (unqualified), cloud folder, directory

**Item**:
Anything in a Fusion Folder that is not itself a Fusion Folder. Most Items are
Designs, but Drawings, electronics documents and untranslated uploads are Items too.
_Avoid_: file, cloud file, document, entry

**Design**:
An Item that opens as a Fusion 3D model and is therefore exportable. The only kind of
Item this tool exports.
_Avoid_: CAD file, model, part, component, document

**Drawing**:
An Item holding a 2D production drawing of a Design. A distinct Item, not part of the
Design it depicts, and not exportable to either output format.
_Avoid_: 2D file, sheet, plan

**Linked Design**:
A Design that references other Designs rather than containing their geometry. Its
Fusion Archive carries only the references, so a Linked Design cannot be archived as
a single self-contained file.
_Avoid_: assembly, parent design, external reference

**Child Design**:
A Design referenced by a Linked Design. It is an ordinary Item in its own right,
living in its own Fusion Folder.
_Avoid_: part, sub-assembly, component, dependency

**Untranslated Upload**:
An Item uploaded in a foreign format and never converted, so it is not a Design. Its
stored bytes can be retrieved as they are.
_Avoid_: foreign file, imported file, raw file

## Local side

**Export Target**:
The local root directory chosen by the user, under which the whole exported tree is
written.
_Avoid_: target folder, destination, output directory, root

**Mirror Folder**:
A local directory that stands for exactly one Fusion Project or Fusion Folder, at the
same position in the tree.
_Avoid_: project folder, output folder, subfolder

**Format Folder**:
A local directory holding the exports of one output format, nested inside the Mirror
Folder whose Designs it holds.
_Avoid_: filetype folder, type folder, f3d folder

**Fusion Archive**:
The output format carrying a Design in Fusion's own representation.
_Avoid_: f3d file, native file, backup

**STEP File**:
The output format carrying a Design's geometry in the neutral ISO 10303 exchange
format.
_Avoid_: step export, neutral file, exchange file

## The act of exporting

**Export Run**:
One invocation of the tool: a chosen set of Fusion Projects written to one Export
Target.
_Avoid_: export, job, batch, session

**Run Report**:
The record an Export Run leaves behind of what it wrote, skipped and failed, and why.
_Avoid_: log, summary, error file

**Outcome**:
What an Export Run concluded about one Item: Exported, Exported With Warning,
Skipped, or Failed.
_Avoid_: status, result, state

**Reference Graph**:
The record of which Linked Designs reference which Child Designs, and where each was
written. What a reader needs in order to reassemble an assembly from the output.
_Avoid_: dependency tree, manifest, link map

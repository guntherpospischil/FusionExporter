# In-app Fusion add-in, not a cloud service

Status: accepted

Three platforms can export Fusion designs: the in-app API inside a running Fusion
session, Autodesk Platform Services from a server, and the Fusion Automation API. We
chose the in-app add-in, because this tool is something a person runs on their own
machine to fill a folder they picked, and the add-in is the only route where that is
all it is — no application registration, no client secret, no consent flow, and
access to exactly the data the signed-in user can already see.

## Considered options

**APS cloud service.** The only route that produces a genuine `.f3z`, and so the only
one that can archive a Linked Design as a self-contained file; Model Derivative
officially translates F3D to STEP. Rejected because reaching a user's own Fusion hub
still requires interactive three-legged sign-in, so it is not unattended either; the
per-design pipeline is long (queue a download job, poll, fetch via signed URL,
re-upload to our own storage bucket because translation will not accept a Data
Management URN, queue a translation, poll, download); and a local program is still
needed to write the folder tree. Whether translation accepts the `.f3z` it just
produced is unverified — if not, that is two downloads per design.

**Fusion Automation API.** The only genuinely supported unattended route. Rejected on
cost and shape: billed per processing hour on wall-clock time including transfers, one
work item hard-capped at one hour so a hub must be sharded across many, writes
confined to the work item's working directory so files must still be pulled back, and
likely a different language binding from the Python in-app API.

**Hybrid** — add-in for everything, APS only for Linked Designs' `.f3z`. Rejected
because it drags the entire registration, secret and staging-bucket apparatus into the
project for a minority of files, leaving two complete data paths to maintain.

## Consequences

Two follow directly and are not obvious from the code:

**A supervisor process is mandatory, not a refinement.** Autodesk's own threading
documentation states that the yield call a long batch loop requires "will likely
result in Fusion crashing at some point", and a complex mesh can hang STEP conversion
indefinitely with no error. Fusion is single-threaded for API work, so nothing inside
it can detect or interrupt either condition. Killing and relaunching the process is
the only remedy available, and nothing inside Fusion can kill Fusion.

**No Linked Design can be archived as a self-contained Fusion file, ever.** The
in-app API has no `.f3z` capability, and the `.f3d` it writes for such a design holds
references, not geometry. This is a permanent capability gap accepted with this
decision, mitigated by exporting every Child Design at its own location, recording the
Reference Graph, and warning in the folder that holds the affected archive. Anyone
who later needs real `.f3z` files is looking at the APS route above, which is why its
rejection is recorded here rather than forgotten.

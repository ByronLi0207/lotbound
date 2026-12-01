"""Write portable owner fields in the source distribution."""

import tarfile
from pathlib import Path

from setuptools import setup
from setuptools.command.sdist import sdist


class CanonicalSdist(sdist):
    @staticmethod
    def _canonical_owner(member):
        member.uid = member.gid = 0
        member.uname = member.gname = "root"
        member.pax_headers.clear()
        return member

    def make_archive(self, base_name, format, root_dir=None, base_dir=None, owner=None, group=None):
        if format != "gztar":
            return super().make_archive(base_name, format, root_dir, base_dir, owner, group)

        # Setuptools resolves configured owner names through the host account
        # database. Apply literal tar values so missing accounts cannot affect them.
        output = Path(f"{base_name}.tar.gz")
        self.mkpath(str(output.parent))
        if not self.dry_run:
            base_dir = base_dir or "."
            source = Path(root_dir or ".") / base_dir
            with tarfile.open(output, "w:gz", format=tarfile.PAX_FORMAT) as archive:
                archive.add(source, arcname=base_dir, filter=self._canonical_owner)
        return str(output)


setup(cmdclass={"sdist": CanonicalSdist})

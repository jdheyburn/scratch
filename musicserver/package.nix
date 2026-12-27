{ lib
, python3
,
}:

# A library, so buildPythonPackage: musiclib's package lists it as a dependency.
python3.pkgs.buildPythonPackage {
  pname = "musicserver";
  version = "0.1.0";
  pyproject = true;

  src = ./.;

  build-system = [ python3.pkgs.hatchling ];

  nativeCheckInputs = [ python3.pkgs.pytestCheckHook ];

  pythonImportsCheck = [ "musicserver.ssh" ];

  meta = {
    description = "Running commands on the music server, shared by musiclib and musictrack";
    homepage = "https://github.com/jdheyburn/scratch/tree/main/musicserver";
    license = lib.licenses.asl20;
  };
}

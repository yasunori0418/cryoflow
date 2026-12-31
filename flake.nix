{
  description = "A plugin-driven columnar data processing CLI tool built on Polars LazyFrame.";

  outputs =
    { self, ... }@args:
    let
      # Dependencies are managed in .tack/pins.toml instead of flake inputs.
      # Consumers that pin cryoflow with tack pass their follows / omit_inputs as tackOverrides.
      # Take it from args, because Nix treats a named formal argument as a flake input.
      tack = (import ./.tack) { overrides = args.tackOverrides or { }; };
      # The `_`-prefixed attributes and __functor are tack internals, not inputs.
      pins = removeAttrs tack [
        "_meta"
        "_patched"
        "__functor"
      ];
      # flake-parts resolves inputs' from self.inputs, not from the inputs argument.
      inputs = pins // {
        self = self // {
          inputs = pins;
        };
      };
    in
    inputs.flake-parts.lib.mkFlake { inherit inputs; } {
      imports = [ ./dev/flake-module.nix ];
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];
      perSystem =
        {
          # config,
          # self',
          # inputs',
          pkgs,
          # system,
          ...
        }:
        let
          # 1. Load project metadata
          workspace = inputs.uv2nix.lib.workspace.loadWorkspace { workspaceRoot = ./.; };

          # 2. Constructing a base Python set
          pythonBase = pkgs.callPackage inputs.pyproject-nix.build.packages {
            python = pkgs.python312;
          };

          # 3. Generate Nix overlay from `uv.lock`
          overlay = workspace.mkPyprojectOverlay {
            sourcePreference = "wheel";
          };

          # 4. Building a Python package set
          pythonSet = pythonBase.overrideScope (
            pkgs.lib.composeManyExtensions [
              inputs.pyproject-build-systems.overlays.wheel
              overlay
            ]
          );
        in
        {
          packages = {
            default = pythonSet.mkVirtualEnv "cryoflow-env" workspace.deps.default;
            # Test environment including dev dependency group (pytest, numpy, etc.)
            test = pythonSet.mkVirtualEnv "cryoflow-test-env" workspace.deps.all;
          };

          # Expose workspace and pythonSet for dev/flake-module.nix
          legacyPackages = {
            inherit workspace pythonSet;
          };
        };
    };
}

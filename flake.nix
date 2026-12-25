# SPDX-FileCopyrightText: 2026 Antonio De Gaetano <antux912012@users.noreply.github.com>
# SPDX-License-Identifier: BSD-3-Clause
{
  description = "PyMOL-GTK — Experimental GTK4/Libadwaita Port of Open-Source PyMOL";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs = { self, nixpkgs }:
    let
      supportedSystems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs supportedSystems;
    in
    {
      packages = forAllSystems (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          mmtf-cpp = pkgs.stdenv.mkDerivation {
            pname = "mmtf-cpp";
            version = "1.1.0";
            src = pkgs.fetchFromGitHub {
              owner = "rcsb";
              repo = "mmtf-cpp";
              rev = "v1.1.0";
              hash = "sha256-0000000000000000000000000000000000000000000=";
            };
            dontBuild = true;
            installPhase = ''
              mkdir -p $out/include
              cp -R include/* $out/include/
            '';
          };
          pythonEnv = pkgs.python3.withPackages (ps: with ps; [
            numpy
            pygobject3
            pycairo
          ]);
        in
        {
          default = pkgs.python3Packages.buildPythonApplication {
            pname = "pymol-gtk";
            version = "0.0.12";
            format = "pyproject";

            src = self;

            nativeBuildInputs = with pkgs; [
              cmake
              ninja
              pkg-config
              wrapGAppsHook4
              gobject-introspection
              python3Packages.setuptools
              python3Packages.wheel
            ];

            buildInputs = with pkgs; [
              gtk4
              libadwaita
              gtksourceview5
              glib
              librsvg
              libepoxy
              libGL
              libGLU
              glew
              glm
              freetype
              libpng
              libxml2
              msgpack-cxx
              nlohmann_json
              mmtf-cpp
              gsettings-desktop-schemas
            ];

            propagatedBuildInputs = [ pythonEnv ];

            CPPFLAGS = "-I${mmtf-cpp}/include";
            CXXFLAGS = "-I${mmtf-cpp}/include";

            postInstall = ''
              install -Dm755 flatpak/pymol-gtk-launcher $out/bin/pymol-gtk
              install -Dm644 flatpak/io.github.antux912012.PyMOLGTK.desktop \
                $out/share/applications/io.github.antux912012.PyMOLGTK.desktop
              install -Dm644 flatpak/io.github.antux912012.PyMOLGTK.metainfo.xml \
                $out/share/metainfo/io.github.antux912012.PyMOLGTK.metainfo.xml
              for s in 16 24 32 48 64 128 256 512; do
                install -Dm644 "flatpak/icons/''${s}x''${s}/io.github.antux912012.PyMOLGTK.png" \
                  "$out/share/icons/hicolor/''${s}x''${s}/apps/io.github.antux912012.PyMOLGTK.png"
              done
              install -Dm644 LICENSE $out/share/licenses/pymol-gtk/LICENSE
              install -Dm644 LICENSE.packaging $out/share/licenses/pymol-gtk/LICENSE.packaging
              install -Dm644 NOTICE $out/share/licenses/pymol-gtk/NOTICE
            '';

            meta = with pkgs.lib; {
              description = "Experimental GTK4/Libadwaita port of Open-Source PyMOL";
              homepage = "https://github.com/Antux912012/Pymol-gtk";
              license = with licenses; [ bsd3 ];
              mainProgram = "pymol-gtk";
              platforms = platforms.linux;
            };
          };
        });

      devShells = forAllSystems (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          default = pkgs.mkShell {
            inputsFrom = [ self.packages.${system}.default ];
            packages = with pkgs; [
              git
            ];
          };
        });
    };
}

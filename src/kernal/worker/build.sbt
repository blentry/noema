ThisBuild / scalaVersion := "2.13.4"
ThisBuild / organization := "local.noema"
ThisBuild / version := "0.1.0"

lazy val writeRuntimeClasspath = taskKey[File]("writes the runtime dependency classpath")

lazy val root = (project in file("."))
  .settings(
    name := "noema-mmt-worker",
    Compile / unmanagedJars += Attributed.blank(file(sys.props("noema.mmt.jar"))),
    libraryDependencies += "com.fasterxml.jackson.core" % "jackson-databind" % "2.15.2",
    Compile / target := file(sys.props("noema.build.dir")) / "classes",
    Compile / packageBin / artifactPath := file(sys.props("noema.build.dir")) / "noema-mmt-worker.jar",
    writeRuntimeClasspath := {
      val output = file(sys.props("noema.build.dir")) / "runtime.classpath"
      val dependencies = (Compile / dependencyClasspath).value.files
      IO.write(output, dependencies.map(_.getAbsolutePath).mkString(java.io.File.pathSeparator))
      output
    }
  )

package noema

import java.io.{BufferedReader, File => JFile, InputStreamReader, PrintStream}
import java.nio.file.{Files, Path => JPath, Paths}
import java.security.MessageDigest
import java.util.HexFormat
import scala.jdk.CollectionConverters._

import com.fasterxml.jackson.databind.JsonNode
import com.fasterxml.jackson.databind.ObjectMapper
import com.fasterxml.jackson.databind.node.{ArrayNode, ObjectNode}
import info.kwarc.mmt.api._
import info.kwarc.mmt.api.archives.Archive
import info.kwarc.mmt.api.checking.{Checker, CheckingEnvironment, RelationHandler}
import info.kwarc.mmt.api.frontend.{Controller, NotFound}
import info.kwarc.mmt.api.parser.ParsingStream
import info.kwarc.mmt.api.utils.FilePath

object WorkerMain {
  private val mapper = new ObjectMapper()
  private var controller: Controller = _
  private var root: JPath = _
  private var semantics: SemanticOperations = _
  private var adoption: AdoptionOperations = _
  private var goals: GoalOperations = _
  private var quantities: QuantityOperations = _
  private var inputRefs = mapper.createArrayNode()
  private var workspaceLoaded = false
  private var workspaceValid = false
  private var activeSource = ""
  private val declarationSources = scala.collection.mutable.Map[String,String]()

  def main(args: Array[String]): Unit = {
    val protocol = System.out
    System.setOut(System.err)
    if (args.length != 1) {
      System.err.println("expected one isolated workspace directory")
      System.exit(64)
    }

    root = Paths.get(args(0)).toRealPath()
    controller = new Controller() {
      override protected def retrieve(nf: NotFound): Unit =
        throw GetError(nf.path, "missing dependency in explicit source closure")
      override def add(element: StructuralElement, position: AddPosition): Unit = {
        val path = element.path.toPath
        if(activeSource.nonEmpty) {
          declarationSources.get(path).foreach { previous =>
            if(previous != activeSource) throw new IllegalArgumentException("declaration identity is already owned by " + previous)
          }
          declarationSources(path) = activeSource
        }
        super.add(element,position)
      }
    }
    controller.setHome(root.toFile)
    semantics = new SemanticOperations(controller, mapper)
    adoption = new AdoptionOperations(controller, mapper, semantics, declarationSources)
    goals = new GoalOperations(controller, mapper, semantics, adoption)
    quantities = new QuantityOperations(controller, mapper, semantics, adoption, declarationSources)
    val input = new BufferedReader(new InputStreamReader(System.in, "UTF-8"))
    var running = true
    try {
      while (running) {
        val line = input.readLine()
        if (line == null) running = false
        else {
          var requestId: Option[JsonNode] = None
          val response = try {
            val request = mapper.readTree(line)
            val id = Option(request.get("id")).map(_.deepCopy[JsonNode]())
            requestId = id
            if (request.path("jsonrpc").asText() != "2.0" || id.isEmpty || !(id.get.isTextual || id.get.isIntegralNumber)
                || !request.path("method").isTextual || (request.has("params") && !request.path("params").isObject)) {
              protocolError(id, -32600, "invalid JSON-RPC request")
            } else {
              val method = request.path("method").asText("")
              val params = Option(request.get("params")).filter(_.isObject)
                .getOrElse(mapper.createObjectNode())
              method match {
                case "workspace.load" => success(id.get, loadWorkspace(params))
                case operation if !workspaceValid && Set("document.parse", "document.check", "judgment.check", "qmt.query", "fragment.translate", "contract.discover", "term.instantiate", "goal.apply", "goal.rules", "quantity.describe", "quantity.discover")(operation) =>
                  success(id.get, failed("worker", "a valid explicit workspace must be loaded first"))
                case "document.parse" => success(id.get, parseDocument(params))
                case "document.check" => success(id.get, checkDocument(params))
                case "judgment.check" => success(id.get, semanticCall("judgment", semantics.judgment(params)))
                case "qmt.query" => success(id.get, semanticCall("query", semantics.query(params)))
                case "goal.apply" => success(id.get, semanticCall("translation", goals.applyProperty(params)))
                case "goal.rules" => success(id.get, semanticCall("query", goals.rules(params)))
                case "quantity.describe" => success(id.get, semanticCall("translation", quantities.describe(params)))
                case "quantity.discover" => success(id.get, semanticCall("query", quantities.discover(params)))
                case "contract.discover" => success(id.get, semanticCall("query", adoption.discover(params)))
                case "term.instantiate" => success(id.get, semanticCall("translation", adoption.instantiate(params)))
                case "fragment.translate" => success(id.get, semanticCall("translation", semantics.translate(params)))
                case "worker.shutdown" =>
                  running = false
                  val result = mapper.createObjectNode()
                  result.put("operation_status", "completed")
                  result.put("closed", true)
                  result.set[JsonNode]("diagnostics", mapper.createArrayNode())
                  success(id.get, result)
                case _ => protocolError(id, -32601, s"method not found: $method")
              }
            }
          } catch {
            case e: com.fasterxml.jackson.core.JsonProcessingException => protocolError(None, -32700, "invalid JSON")
            case e: Throwable => protocolError(requestId, -32603, Option(e.getMessage).getOrElse(e.toString))
          }
          protocol.println(mapper.writeValueAsString(response))
          protocol.flush()
        }
      }
    } finally {
      if (controller != null) controller.cleanup
    }
  }

  private def loadWorkspace(params: JsonNode): ObjectNode = {
    if(workspaceLoaded) return failed("worker", "workspace already loaded; start a fresh worker")
    workspaceLoaded = true
    val result = baseResult()
    val archives = params.path("archives")
    if (!archives.isArray) return failed("parse", "archives must be an array")

    inputRefs = mapper.createArrayNode()
    val loaded = mapper.createArrayNode()
    val errors = mapper.createArrayNode()
    val allowedIds = archives.elements().asScala.map(_.path("id").asText()).toSet
    archives.elements().asScala.foreach { entry =>
      val id = entry.path("id").asText("")
      val relative = entry.path("path").asText("")
      if (id.isEmpty || relative.isEmpty) {
        errors.add(diagnostic("parse", "error", "archive requires id and relative path"))
      } else {
        val candidate = root.resolve(relative).normalize()
        if (!candidate.startsWith(root)) {
          errors.add(diagnostic("worker", "error", "archive path escapes workspace root"))
        } else if (!Files.isDirectory(candidate)) {
          errors.add(diagnostic("worker", "error", s"archive path does not exist: $relative"))
        } else {
          val actual = candidate.toRealPath()
          if (!actual.startsWith(root)) {
            errors.add(diagnostic("worker", "error", "archive symlink escapes workspace root"))
          } else {
            val manifest = actual.resolve("META-INF/MANIFEST.MF")
            if(!Files.isRegularFile(manifest) || !manifest.toRealPath().startsWith(root))
              return failed("worker", "missing or external archive manifest")
            val properties = info.kwarc.mmt.api.utils.File.readProperties(manifest.toFile)
            if(properties.get("id") != Some(id)) return failed("worker", "archive id mismatch")
            if(properties.get("classpath").exists(v => v.trim.nonEmpty && v.trim != "bin"))
              return failed("worker", "archive classpaths must not extend the fixed worker runtime")
            if(Files.exists(actual.resolve("bin"))) return failed("worker", "external archive binaries are not in the fixed runtime")
            val opened = controller.backend.openArchive(actual.toFile)
            if (!opened.exists(_.id == id)) {
              errors.add(diagnostic("worker", "error", s"archive id mismatch: expected $id"))
            } else {
              try {
                val archive = controller.backend.getArchive(id).get
                val source = actual.resolve("source")
                if (Files.isDirectory(source)) {
                  val files = Files.walk(source)
                  val priorities = Map("meta.mmt" -> 0, "module-expressions.mmt" -> 1,
                    "lf.mmt" -> 2, "qf_syntax.mmt" -> 3, "ints_core.mmt" -> 4)
                  val paths = try files.iterator().asScala.filter(path => Files.isRegularFile(path)
                    && path.getFileName.toString.endsWith(".mmt")).toList
                    .sortBy(p => (priorities.getOrElse(p.getFileName.toString, 5), p.toString))
                    finally files.close()
                  val estimates = paths.map { path =>
                    if(!path.toRealPath().startsWith(root)) throw new IllegalArgumentException("source symlink escapes workspace root")
                    val relative = source.relativize(path).toString
                    val provided = scala.collection.mutable.Set[MPath]()
                    val used = scala.collection.mutable.Set[MPath]()
                    // Native superficial parsing, as in MMTStructureEstimator.
                    val estimatorObjects = new info.kwarc.mmt.api.parser.ObjectParser {
                      def isApplicable(format: String) = true
                      def apply(pu: info.kwarc.mmt.api.parser.ParsingUnit)(implicit errors: ErrorHandler) = {
                        // Let MMT resolve native module paths; leave object expressions unparsed.
                        val text = pu.term.trim
                        if(text.contains("?") && !text.exists(_.isWhitespace)) {
                          val pieces = text.split("[?]", 2)
                          val expanded = if(pieces(0).nonEmpty) pu.nsMap.get(pieces(0))
                            .map(_.toString + "?" + pieces(1)).getOrElse(text) else text
                          val path = Path.parseM(expanded, pu.nsMap)
                          used += path
                          info.kwarc.mmt.api.parser.ParseResult(info.kwarc.mmt.api.objects.Context.empty,
                            info.kwarc.mmt.api.objects.Context.empty, info.kwarc.mmt.api.objects.OMMOD(path))
                        } else info.kwarc.mmt.api.parser.DefaultObjectParser(pu)
                      }
                    }
                    val parser = new info.kwarc.mmt.api.parser.KeywordBasedParser(estimatorObjects) {
                      override def seCont(e: StructuralElement)(implicit st: info.kwarc.mmt.api.parser.ParserState): Unit = e match {
                        case t: info.kwarc.mmt.api.modules.Theory => provided += t.path; t.meta.foreach(used += _)
                        case v: info.kwarc.mmt.api.modules.View =>
                          provided += v.path; v.from.paths.collect {case m: MPath => used += m}; v.to.paths.collect {case m: MPath => used += m}
                        case d: info.kwarc.mmt.api.symbols.Structure => d.from.paths.collect {case m: MPath => used += m}
                        case _ =>
                      }
                      override def resolveDeclarationName[A <: info.kwarc.mmt.api.symbols.Declaration](cls: Class[A], parent: info.kwarc.mmt.api.modules.ModuleOrLink, name: LocalName)(implicit st: info.kwarc.mmt.api.parser.ParserState) = name
                      override def getFeatures(m: MPath) = noFeatures
                      override def errorCont(e: => SourceError)(implicit st: info.kwarc.mmt.api.parser.ParserState): Unit = {}
                      override def getParseExt(e: StructuralElement, key: String) = None
                      override def end(e: ContainerElement[_])(implicit st: info.kwarc.mmt.api.parser.ParserState): Unit = {}
                    }
                    parser.init(controller)
                    parser(ParsingStream.fromSourceFile(archive, FilePath(relative.split("/").toList)))(new info.kwarc.mmt.api.parser.StructureParserContinuations(ErrorThrower))
                    (path, provided.toSet, used.toSet -- provided)
                  }
                  var pending = estimates
                  val available = scala.collection.mutable.Set[MPath]()
                  declarationSources.keys.foreach { uri => Path.parse(uri, NamespaceMap.empty) match {
                    case m: MPath => available += m
                    case _ =>
                  }}
                  while (pending.nonEmpty) {
                    val next = pending.indexWhere(x => x._3.subsetOf(available.toSet))
                    if(next < 0) throw new IllegalArgumentException("missing or cyclic theory dependencies: " + pending.flatMap(_._3 -- available).mkString(", "))
                    val (path, provided, _) = pending(next)
                    pending = pending.patch(next, Nil, 1)
                    activeSource = root.relativize(path).toString
                    val relative = source.relativize(path).toString
                    controller.read(ParsingStream.fromSourceFile(archive, FilePath(relative.split("/").toList)), interpret = true, mayImport = false)(ErrorThrower)
                    activeSource = ""
                    available ++= provided
                  }
                }
                loaded.add(id)
                hashFiles(actual, inputRefs)
              } catch {
                case e: Throwable =>
                  errors.add(diagnostic("parse", "error",
                    Option(e.getMessage).getOrElse(e.toString)))
              }
            }
          }
        }
      }
    }

    val actualIds = controller.backend.getArchives.map(_.id).toSet
    val unexpected = actualIds -- allowedIds
    unexpected.foreach(id => errors.add(diagnostic("worker", "error", s"implicit archive loaded: $id")))
    result.put("operation_status", if (errors.isEmpty) "completed" else "failed")
    workspaceValid = errors.isEmpty
    val locations = result.putObject("uri_source_map")
    declarationSources.toList.sortBy(_._1).foreach {case (uri, file) => locations.put(uri,file)}
    result.set[JsonNode]("loaded_archives", loaded)
    result.set[JsonNode]("input_refs", inputRefs)
    result.set[JsonNode]("diagnostics", errors)
    result
  }

  private def hashFiles(directory: JPath, refs: ArrayNode): Unit = {
    val source = directory.resolve("source")
    val manifest = directory.resolve("META-INF").resolve("MANIFEST.MF")
    val stream = if (Files.isDirectory(source)) Files.walk(source) else null
    try {
      val files = List(if (Files.isRegularFile(manifest)) Some(manifest) else None)
        .flatten ++ (if (stream == null) Nil else stream.iterator().asScala
          .filter(path => Files.isRegularFile(path)).toList)
      files.sortBy(_.toString).foreach { path =>
        val digest = MessageDigest.getInstance("SHA-256")
        val in = Files.newInputStream(path)
        try {
          val buffer = new Array[Byte](65536)
          var count = in.read(buffer)
          while (count >= 0) {
            if (count > 0) digest.update(buffer, 0, count)
            count = in.read(buffer)
          }
        } finally in.close()
        val item = mapper.createObjectNode()
        item.put("path", root.relativize(path).toString.replace('\\', '/'))
        item.put("sha256", HexFormat.of().formatHex(digest.digest()))
        refs.add(item)
      }
    } finally if (stream != null) stream.close()
  }

  private def parseDocument(params: JsonNode): ObjectNode = {
    if (params.has("theory")) return semanticCall("parse", semantics.parsing(params))
    val uri = params.path("document_uri").asText("")
    try {
      val element = controller.get(Path.parse(uri, controller.getNamespaceMap))
      val result = baseResult()
      result.put("operation_status", "completed")
      result.put("document_uri", uri)
      result.put("element_kind", element.getClass.getSimpleName)
      result.set[JsonNode]("input_refs", mapper.createArrayNode())
      result.set[JsonNode]("diagnostics", mapper.createArrayNode())
      result
    } catch {
      case e: Throwable => failed("name_resolution", Option(e.getMessage).getOrElse(e.toString))
    }
  }

  private def checkDocument(params: JsonNode): ObjectNode = {
    val uri = params.path("document_uri").asText("")
    try {
      val path = Path.parse(uri, controller.getNamespaceMap)
      val element = controller.get(path)
      val checker = controller.extman.get(classOf[Checker], "mmt").getOrElse {
        throw new IllegalStateException("MMT structure checker is not registered")
      }
      val environment = CheckingEnvironment(
        controller.simplifier, ErrorThrower, RelationHandler.ignore, MMTTask.generic,
      )
      checker(element)(environment)
      val result = baseResult()
      result.put("operation_status", "completed")
      result.put("structure_check", "well_formed")
      result.put("element_kind", element.getClass.getSimpleName)
      result.set[JsonNode]("input_refs", mapper.createArrayNode())
      result.set[JsonNode]("diagnostics", mapper.createArrayNode())
      result
    } catch {
      case e: Throwable => failed("structure", Option(e.getMessage).getOrElse(e.toString))
    }
  }

  private def baseResult(): ObjectNode = mapper.createObjectNode()

  private def semanticCall(category: String, f: => ObjectNode): ObjectNode = {
    try f catch {
      case e: Throwable => semantics.error(category, Option(e.getMessage).getOrElse(e.toString),
        if(category == "translation") "unsupported" else "failed")
    }
  }

  private def unsupported(category: String, message: String): ObjectNode = {
    val result = baseResult()
    result.put("operation_status", "unsupported")
    result.set[JsonNode]("input_refs", mapper.createArrayNode())
    val diagnostics = mapper.createArrayNode()
    diagnostics.add(diagnostic(category, "warning", message))
    result.set[JsonNode]("diagnostics", diagnostics)
    result
  }

  private def failed(category: String, message: String): ObjectNode = {
    val result = baseResult()
    result.put("operation_status", "failed")
    result.set[JsonNode]("input_refs", mapper.createArrayNode())
    val diagnostics = mapper.createArrayNode()
    diagnostics.add(diagnostic(category, "error", message))
    result.set[JsonNode]("diagnostics", diagnostics)
    result
  }

  private def diagnostic(category: String, severity: String, message: String): ObjectNode = {
    val item = mapper.createObjectNode()
    item.put("category", category)
    item.put("severity", severity)
    item.put("message", message)
    item
  }

  private def success(id: JsonNode, result: JsonNode): ObjectNode = {
    result.asInstanceOf[ObjectNode].set[JsonNode]("input_refs", inputRefs.deepCopy[JsonNode]())
    val response = mapper.createObjectNode()
    response.put("jsonrpc", "2.0")
    response.set[JsonNode]("id", id)
    response.set[JsonNode]("result", result)
    response
  }

  private def protocolError(id: Option[JsonNode], code: Int, message: String): ObjectNode = {
    val response = mapper.createObjectNode()
    response.put("jsonrpc", "2.0")
    response.set[JsonNode]("id", id.getOrElse(mapper.getNodeFactory.nullNode()))
    val error = mapper.createObjectNode()
    error.put("code", code)
    error.put("message", message)
    response.set[JsonNode]("error", error)
    response
  }
}

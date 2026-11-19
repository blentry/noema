package noema
import info.kwarc.mmt.api._
import info.kwarc.mmt.api.objects.OMS
import info.kwarc.mmt.api.parser.LexFunction
import info.kwarc.mmt.api.uom.{RepresentedRealizedType, Atomic}

object DecimalInteger extends Atomic[BigInt] {
  val cls = classOf[BigInt]
  def asString = "noema-mathematical-integer"
  override def fromString(s: String): BigInt = {
    require(s.matches("-?(0|[1-9][0-9]*)"), "invalid exact decimal integer")
    BigInt(s)
  }
  override def lex = Some(new LexFunction {
    def trigger = None
    def applicable(s: String,i: Int): Boolean = {
      def digit(c:Char) = c >= '0' && c <= '9'
      val start=digit(s(i)) || (s(i)=='-' && i+1<s.length && digit(s(i+1)))
      start && (i==0 || (!s(i-1).isLetterOrDigit && s(i-1)!='_'))
    }
    def apply(s:String,index:Int): (String,String) = {
      var end=index
      if(s(end)=='-') end+=1
      while(end<s.length && s(end)>='0' && s(end)<='9') end+=1
      val text=s.substring(index,end); (text,text)
    }
    def unapply(s:String):String = s
  })
}
object IntegerLiteral extends RepresentedRealizedType(
  OMS(Path.parseS("http://noema.local/arith?QF_Syntax?Int", NamespaceMap.empty)), DecimalInteger
)

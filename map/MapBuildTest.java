import java.util.Map;
import java.util.Objects;

/** Checks of the tag mapping: {@code java -ea -cp planetiler.jar MapBuildTest.java} (JDK 22 or newer). */
public class MapBuildTest {

  public static void main(String[] args) {
    equal("primary", MapBuild.roadClass("primary_link"));
    equal("unclassified", MapBuild.roadClass("unclassified"));
    equal("residential", MapBuild.roadClass("living_street"));
    equal("track", MapBuild.roadClass("track"));
    equal(null, MapBuild.roadClass("proposed"));
    equal(null, MapBuild.roadClass(null));

    equal(true, MapBuild.isMinorDetail("sidewalk", null));
    equal(true, MapBuild.isMinorDetail(null, "driveway"));
    equal(false, MapBuild.isMinorDetail(null, "alley"));

    equal(3, MapBuild.trackGrade("grade3"));
    equal(null, MapBuild.trackGrade("grade9"));
    equal(null, MapBuild.trackGrade(null));

    equal("hiking", MapBuild.waymarkedKind("foot"));
    equal("mtb", MapBuild.waymarkedKind("mtb"));
    equal(null, MapBuild.waymarkedKind("bus"));

    equal("red", MapBuild.waymarkedColour("red:white:red_bar", "blue"));
    equal("blue", MapBuild.waymarkedColour(null, " Blue "));
    equal("#d8232a", MapBuild.waymarkedColour(":white:red_dot", "#D8232A"));
    equal("red", MapBuild.waymarkedColour("none:white:red_dot", "red"));
    equal(null, MapBuild.waymarkedColour("none:white:red_dot", null));
    equal(null, MapBuild.waymarkedColour(null, null));

    equal(false, MapBuild.isSigned("proposed"));
    equal(true, MapBuild.isSigned("alternate"));
    equal(true, MapBuild.isSigned(null));

    // Whom a way is closed to: m(otorcycle), c(ar), b(icycle), f(oot).
    equal(null, closedTo(Map.of()));
    equal(null, closedTo(Map.of("highway", "track", "tracktype", "grade2")));
    equal("mcbf", closedTo(Map.of("access", "no")));
    equal("mcbf", closedTo(Map.of("access", "private")));
    equal("mc", closedTo(Map.of("motor_vehicle", "no")));
    equal("mcb", closedTo(Map.of("vehicle", "no")));
    equal("m", closedTo(Map.of("motorcycle", "no")));
    equal("c", closedTo(Map.of("motorcar", "no")));
    equal("b", closedTo(Map.of("bicycle", "no")));
    equal("f", closedTo(Map.of("foot", "no")));
    // The most specific tag wins, both ways.
    equal("mc", closedTo(Map.of("vehicle", "no", "bicycle", "yes")));
    equal("c", closedTo(Map.of("motor_vehicle", "no", "motorcycle", "designated")));
    equal("mc", closedTo(Map.of("access", "yes", "motor_vehicle", "private")));
    equal("mcb", closedTo(Map.of("access", "no", "foot", "permissive")));
    // Farm and forest traffic only: closed to motor vehicles, not to the others.
    equal("mc", closedTo(Map.of("access", "forestry")));
    equal("mc", closedTo(Map.of("motor_vehicle", "agricultural;forestry")));
    // Limited access is not a ban, also as one of several values.
    equal(null, closedTo(Map.of("access", "destination")));
    equal(null, closedTo(Map.of("motor_vehicle", "forestry; destination")));
    equal(null, closedTo(Map.of("vehicle", "permissive", "bicycle", "dismount")));
    System.out.println("MapBuildTest passed");
  }

  private static String closedTo(Map<String, String> tags) {
    return MapBuild.closedTo(tags::get);
  }

  private static void equal(Object expected, Object actual) {
    if (!Objects.equals(expected, actual)) {
      throw new AssertionError("expected " + expected + ", got " + actual);
    }
  }
}

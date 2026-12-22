import com.onthegomap.planetiler.FeatureCollector;
import com.onthegomap.planetiler.FeatureMerge;
import com.onthegomap.planetiler.ForwardingProfile;
import com.onthegomap.planetiler.Planetiler;
import com.onthegomap.planetiler.VectorTile;
import com.onthegomap.planetiler.config.Arguments;
import com.onthegomap.planetiler.geo.GeometryException;
import com.onthegomap.planetiler.reader.SourceFeature;
import com.onthegomap.planetiler.reader.osm.OsmElement;
import com.onthegomap.planetiler.reader.osm.OsmRelationInfo;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.function.UnaryOperator;
import org.openmaptiles.OpenMapTilesProfile;

/**
 * Builds TrackPilot's vector map of a region (trackpilot-android #120): the OpenMapTiles schema, so that the
 * OpenFreeMap styles draw it unchanged, plus two layers of our own:
 *
 * <ul>
 * <li>{@code tp_road}: every road class from {@code --road_minzoom} (8), with the exact {@code highway} value. The
 * OpenMapTiles layer {@code transportation} has tertiary roads only from z11 and minor roads, tracks and paths only from
 * z12, and joins unclassified and residential roads into one class. {@code closed} names the travellers the way is
 * explicitly closed to, see {@link #closedTo}.</li>
 * <li>{@code tp_waymarked}: waymarked routes from OSM route relations; left out with {@code --waymarked=false}.</li>
 * </ul>
 *
 * Run with {@code java -cp planetiler.jar MapBuild.java --osm_path=region.osm.pbf --output=region.pmtiles --download}.
 */
public class MapBuild {

  static final String ROAD_LAYER = "tp_road";
  static final String WAYMARKED_LAYER = "tp_waymarked";
  static final int MAX_ZOOM = 14;
  /** From here on waymarked routes carry their name, number and symbol, and roads their surface. */
  static final int DETAIL_ZOOM = 12;
  /** From here on tracks carry their grade. */
  static final int GRADE_ZOOM = 10;

  public static void main(String[] args) throws Exception {
    Arguments arguments = Arguments.fromArgsOrConfigFile(args);
    Path sources = arguments.file("download_dir", "download directory", Path.of("data", "sources"));
    int roadMinZoom = arguments.getInteger("road_minzoom", "first zoom of tp_road", 8);
    int roadMaxZoom = arguments.getInteger("road_maxzoom", "last zoom of tp_road", MAX_ZOOM);
    boolean closed = arguments.getBoolean("closed", "add to tp_road whom a way is closed to", true);
    boolean roads = arguments.getBoolean("roads", "add the layer tp_road", true);
    boolean waymarked = arguments.getBoolean("waymarked", "add the layer tp_waymarked", true);
    // The sea is a 900 MB download that a landlocked region does not need.
    boolean sea = arguments.getBoolean("sea", "draw the sea", false);

    Planetiler planetiler = Planetiler.create(arguments)
      .setDefaultLanguages(List.of("cs", "sk", "en", "de", "pl"))
      .setProfile(runner -> {
        var profile = new OpenMapTilesProfile(runner);
        if (roads) {
          var layer = new Roads(roadMinZoom, roadMaxZoom, closed);
          profile.registerSourceHandler(OpenMapTilesProfile.OSM_SOURCE, layer);
          profile.registerHandler(layer);
        }
        if (waymarked) {
          var layer = new Waymarked();
          profile.registerSourceHandler(OpenMapTilesProfile.OSM_SOURCE, layer);
          profile.registerHandler(layer);
        }
        return profile;
      })
      .addShapefileSource("EPSG:3857", OpenMapTilesProfile.LAKE_CENTERLINE_SOURCE,
        sources.resolve("lake_centerline.shp.zip"),
        "https://dev.maptiler.download/geodata/omt/lake_centerline.shp.zip")
      .addNaturalEarthSource(OpenMapTilesProfile.NATURAL_EARTH_SOURCE,
        sources.resolve("natural_earth_vector.sqlite.zip"),
        "https://dev.maptiler.download/geodata/omt/natural_earth_vector.sqlite.zip");
    if (sea) {
      planetiler.addShapefileSource(OpenMapTilesProfile.WATER_POLYGON_SOURCE,
        sources.resolve("water-polygons-split-3857.zip"),
        "https://osmdata.openstreetmap.de/download/water-polygons-split-3857.zip");
    }
    planetiler
      .addOsmSource(OpenMapTilesProfile.OSM_SOURCE, Path.of("region.osm.pbf"))
      .setOutput(Path.of("region.pmtiles"))
      .run();
  }

  /** The road classes of {@code tp_road}: the {@code highway} value, links joined to their road; null for the rest. */
  static String roadClass(String highway) {
    if (highway == null) {
      return null;
    }
    return switch (highway) {
      case "motorway", "motorway_link" -> "motorway";
      case "trunk", "trunk_link" -> "trunk";
      case "primary", "primary_link" -> "primary";
      case "secondary", "secondary_link" -> "secondary";
      case "tertiary", "tertiary_link" -> "tertiary";
      case "unclassified", "road" -> "unclassified";
      case "residential", "living_street" -> "residential";
      case "service", "track", "path", "footway", "cycleway", "bridleway", "pedestrian", "steps" -> highway;
      default -> null;
    };
  }

  /** Pavements, crossings, driveways and parking aisles: clutter at an overview, kept only at the last zoom. */
  static boolean isMinorDetail(String footway, String service) {
    return footway != null && Set.of("sidewalk", "crossing", "traffic_island").contains(footway) ||
      service != null && Set.of("driveway", "parking_aisle", "drive-through").contains(service);
  }

  /** Grade 1 to 5 of {@code tracktype}, or null. */
  static Integer trackGrade(String tracktype) {
    return tracktype != null && tracktype.matches("grade[1-5]") ? tracktype.charAt(5) - '0' : null;
  }

  /**
   * Whom a way is explicitly closed to (trackpilot-android #243, for #250): a letter each for a motorcycle (m), car (c),
   * bicycle (b) and pedestrian (f), in this order, or null when it is closed to none of them. The most specific tag
   * decides, so {@code vehicle=no} with {@code bicycle=yes} is open to a bicycle. A missing tag closes nothing.
   *
   * @param tag the value of a tag of the way, or null
   */
  static String closedTo(UnaryOperator<String> tag) {
    String closed = (isClosed(tag, true, "motorcycle", "motor_vehicle", "vehicle", "access") ? "m" : "") +
      (isClosed(tag, true, "motorcar", "motor_vehicle", "vehicle", "access") ? "c" : "") +
      (isClosed(tag, false, "bicycle", "vehicle", "access") ? "b" : "") +
      (isClosed(tag, false, "foot", "access") ? "f" : "");
    return closed.isEmpty() ? null : closed;
  }

  /** Whether the first of {@code keys} that the way has bans; of several values all must ban. */
  private static boolean isClosed(UnaryOperator<String> tag, boolean motor, String... keys) {
    for (String key : keys) {
      String value = tag.apply(key);
      if (value != null && !value.isBlank()) {
        return Arrays.stream(value.split(";")).map(String::strip).allMatch(one -> switch (one) {
          case "no", "private" -> true;
          case "agricultural", "forestry" -> motor;
          default -> false;
        });
      }
    }
    return false;
  }

  /** The kind of a waymarked route by its {@code route} tag, or null for other routes. */
  static String waymarkedKind(String route) {
    if (route == null) {
      return null;
    }
    return switch (route) {
      case "hiking", "foot" -> "hiking";
      case "bicycle", "mtb", "horse", "ski" -> route;
      default -> null;
    };
  }

  /** Whether the route exists on the ground; planned ones are mapped with {@code state=proposed}. */
  static boolean isSigned(String state) {
    return !"proposed".equals(state);
  }

  /** The line colour of a route: the first part of {@code osmc:symbol}, else {@code colour}, or null. */
  static String waymarkedColour(String osmcSymbol, String colour) {
    if (osmcSymbol != null) {
      String first = osmcSymbol.split(":", 2)[0].strip().toLowerCase(Locale.ROOT);
      // "none" says that the route has a mark, but no colour of its own.
      if (first.matches("[a-z]+") && !first.equals("none")) {
        return first;
      }
    }
    return colour == null || colour.isBlank() ? null : colour.strip().toLowerCase(Locale.ROOT);
  }

  /**
   * The length in pixels below which a joined line is left out: dots at an overview. Small, because a road is cut
   * wherever its class changes, and leaving out the short pieces makes gaps.
   */
  static double minLength(int zoom) {
    return zoom <= 9 ? 0.5 : 0;
  }

  static class Roads implements ForwardingProfile.FeatureProcessor, ForwardingProfile.LayerPostProcessor {
    private final int minZoom;
    private final int maxZoom;
    private final boolean closed;

    Roads(int minZoom, int maxZoom, boolean closed) {
      this.minZoom = minZoom;
      this.maxZoom = maxZoom;
      this.closed = closed;
    }

    @Override
    public String name() {
      return ROAD_LAYER;
    }

    @Override
    public void processFeature(SourceFeature source, FeatureCollector features) {
      if (!source.canBeLine() || source.hasTag("area", "yes")) {
        return;
      }
      String roadClass = roadClass(source.getString("highway"));
      if (roadClass == null) {
        return;
      }
      int from = isMinorDetail(source.getString("footway"), source.getString("service")) ? MAX_ZOOM : minZoom;
      if (from > maxZoom) {
        return;
      }
      features.line(ROAD_LAYER)
        .setZoomRange(from, maxZoom)
        .setMinPixelSize(0)
        .setBufferPixels(4)
        .setAttr("class", roadClass)
        .setAttr("closed", closed ? closedTo(source::getString) : null)
        // At an overview every change of grade would cut the line into pieces too short to keep.
        .setAttrWithMinzoom("grade", roadClass.equals("track") ? trackGrade(source.getString("tracktype")) : null,
          GRADE_ZOOM)
        .setAttrWithMinzoom("surface", source.getString("surface"), DETAIL_ZOOM);
    }

    @Override
    public List<VectorTile.Feature> postProcess(int zoom, List<VectorTile.Feature> items) throws GeometryException {
      return FeatureMerge.mergeLineStrings(items, minLength(zoom), zoom >= MAX_ZOOM ? 0 : 0.25, 4);
    }
  }

  record Waymark(long id, String kind, String colour, String network, String ref, String name, String symbol)
    implements OsmRelationInfo {

    /** Routes of the same kind and colour share one line. */
    String line() {
      return kind + "/" + colour;
    }
  }

  static class Waymarked implements ForwardingProfile.OsmRelationPreprocessor, ForwardingProfile.FeatureProcessor,
    ForwardingProfile.LayerPostProcessor {

    @Override
    public String name() {
      return WAYMARKED_LAYER;
    }

    @Override
    public List<OsmRelationInfo> preprocessOsmRelation(OsmElement.Relation relation) {
      String kind = relation.hasTag("type", "route") && isSigned(relation.getString("state"))
        ? waymarkedKind(relation.getString("route")) : null;
      if (kind == null) {
        return List.of();
      }
      String symbol = relation.getString("osmc:symbol");
      return List.of(new Waymark(relation.id(), kind, waymarkedColour(symbol, relation.getString("colour")),
        relation.getString("network"), relation.getString("ref"), relation.getString("name"), symbol));
    }

    @Override
    public void processFeature(SourceFeature source, FeatureCollector features) {
      if (!source.canBeLine()) {
        return;
      }
      List<Waymark> marks = source.relationInfo(Waymark.class).stream().map(member -> member.relation()).distinct()
        .toList();
      List<String> lines = marks.stream().map(Waymark::line).distinct().sorted().toList();
      List<String> drawn = new ArrayList<>();
      for (Waymark mark : marks) {
        // The style draws lines that share a way side by side: lane 0 to lanes - 1.
        Map<String, Object> lane = Map.of("lane", lines.indexOf(mark.line()), "lanes", lines.size());
        if (!drawn.contains(mark.line())) {
          drawn.add(mark.line());
          line(features, mark, lane).setZoomRange(8, DETAIL_ZOOM - 1);
        }
        line(features, mark, lane).setZoomRange(DETAIL_ZOOM, MAX_ZOOM)
          .setAttr("network", mark.network())
          .setAttr("ref", mark.ref())
          .setAttr("name", mark.name())
          .setAttr("symbol", mark.symbol());
      }
    }

    private static FeatureCollector.Feature line(FeatureCollector features, Waymark mark, Map<String, Object> lane) {
      return features.line(WAYMARKED_LAYER)
        .setMinPixelSize(0)
        .setBufferPixels(4)
        .setAttr("kind", mark.kind())
        .setAttr("colour", mark.colour())
        .putAttrs(lane);
    }

    @Override
    public List<VectorTile.Feature> postProcess(int zoom, List<VectorTile.Feature> items) throws GeometryException {
      return FeatureMerge.mergeLineStrings(items, minLength(zoom), zoom >= MAX_ZOOM ? 0 : 0.25, 4);
    }
  }
}
